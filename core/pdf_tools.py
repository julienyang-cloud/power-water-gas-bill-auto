"""PDF 解密（pikepdf / pymupdf 雙引擎）與文字擷取（pdfplumber + PaddleOCR 備援）。"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from parsers.base import normalize_text

# PaddleOCR 初始化很慢（數十秒），所以做成全域 singleton
_ocr_engine: Any = None
_ocr_error: str | None = None


@dataclass
class DecryptResult:
    ok: bool
    message: str
    password_index: int = 0


@dataclass
class ExtractionResult:
    text: str
    char_count: int
    engine: str
    used_ocr: bool = False


# ----------------------------------------------------------------------
# 解密
# ----------------------------------------------------------------------
def _decrypt_with_pikepdf(
    src: Path, dst: Path, passwords: list[str], max_pages: int = 20
) -> DecryptResult:
    import pikepdf

    try:
        with pikepdf.open(str(src)) as pdf:
            if len(pdf.pages) > max_pages:
                return DecryptResult(False, f"PDF 頁數超過上限（{max_pages} 頁）")
            was_encrypted = bool(pdf.is_encrypted)
            pdf.save(str(dst))
        return DecryptResult(
            True,
            "已解密（空密碼 / 僅權限加密）" if was_encrypted else "未加密（直接轉存）",
            0,
        )
    except pikepdf.PasswordError:
        pass

    if not passwords:
        return DecryptResult(False, "PDF 已加密，但未設定 PDF_PASSWORDS")

    for index, password in enumerate(passwords, 1):
        try:
            with pikepdf.open(str(src), password=password) as pdf:
                if len(pdf.pages) > max_pages:
                    return DecryptResult(False, f"PDF 頁數超過上限（{max_pages} 頁）")
                pdf.save(str(dst))
            return DecryptResult(True, f"已解密（使用第 {index} 組密碼）", index)
        except pikepdf.PasswordError:
            continue

    return DecryptResult(False, "PDF 已加密，所有密碼皆無法解密")


def _import_pymupdf():
    """PyMuPDF 2.x 建議 import pymupdf；舊版只有 fitz。"""
    try:
        import pymupdf as fitz  # type: ignore
    except ImportError:
        import fitz  # type: ignore
    return fitz


def _decrypt_with_pymupdf(
    src: Path, dst: Path, passwords: list[str], max_pages: int = 20
) -> DecryptResult:
    fitz = _import_pymupdf()

    document = fitz.open(str(src))
    try:
        if document.page_count > max_pages:
            return DecryptResult(False, f"PDF 頁數超過上限（{max_pages} 頁）")
        if not document.is_encrypted:
            document.save(str(dst))
            return DecryptResult(True, "未加密（直接轉存）", 0)

        if not document.needs_pass:
            document.save(str(dst))
            return DecryptResult(True, "已解密（空密碼 / 僅權限加密）", 0)

        if not passwords:
            return DecryptResult(False, "PDF 已加密，但未設定 PDF_PASSWORDS")

        for index, password in enumerate(passwords, 1):
            if document.authenticate(password):
                document.save(str(dst))
                return DecryptResult(
                    True,
                    f"已解密（使用第 {index} 組密碼，pymupdf）",
                    index,
                )

        return DecryptResult(False, "PDF 已加密，所有密碼皆無法解密")
    finally:
        document.close()


def decrypt_pdf(
    source: Path, target: Path, passwords: list[str], max_pages: int = 20
) -> DecryptResult:
    """依序嘗試 pikepdf、pymupdf，將 PDF 轉存為無加密檔案（頁數上限防資源耗盡）。"""
    source = Path(source)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)

    notes: list[str] = []
    engines = (
        ("pikepdf", _decrypt_with_pikepdf),
        ("pymupdf", _decrypt_with_pymupdf),
    )

    for name, engine in engines:
        try:
            result = engine(source, target, passwords, max_pages)
        except ImportError:
            notes.append(f"{name} 未安裝")
            continue
        except Exception as exc:  # 損壞檔、加密演算法不支援…
            notes.append(f"{name} 錯誤：{exc}")
            continue

        if result.ok:
            if notes:
                result.message += "；" + "，".join(notes)
            return result

        notes.append(f"{name}：{result.message}")

    # 清理可能產生的半成品
    if target.exists():
        try:
            target.unlink()
        except OSError:
            pass

    return DecryptResult(False, "；".join(notes) or "解密失敗")


# ----------------------------------------------------------------------
# 文字擷取
# ----------------------------------------------------------------------
def _count_chars(text: str) -> int:
    return len(re.sub(r"\s", "", text or ""))


def _extract_with_pdfplumber(pdf_path: Path, max_pages: int = 20) -> str:
    import pdfplumber

    chunks: list[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages[:max_pages]:
            try:
                chunks.append(page.extract_text() or "")
            except Exception:
                chunks.append("")
    return normalize_text("\n".join(chunks))


def is_ocr_available() -> bool:
    try:
        import paddleocr  # noqa: F401
    except Exception:
        return False
    return True


def _get_ocr_engine() -> Any:
    global _ocr_engine, _ocr_error
    if _ocr_engine is not None:
        return _ocr_engine
    if _ocr_error is not None:
        raise RuntimeError(_ocr_error)

    try:
        from paddleocr import PaddleOCR

        # PaddleOCR 3.x + paddlepaddle 3.3.x 在部分 CPU 上，oneDNN 會丟出
        # 「ConvertPirAttribute2RuntimeAttribute not support」而完全無法推論，
        # 因此一律關閉 mkldnn（純 CPU 速度差異有限，但穩定得多）。
        try:
            # 關閉額外的文件方向/矯正模型，避免首次執行下載一堆模型
            _ocr_engine = PaddleOCR(
                lang="ch",
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                enable_mkldnn=False,
            )
        except (TypeError, ValueError):
            try:
                _ocr_engine = PaddleOCR(
                    lang="ch", use_angle_cls=True, show_log=False, enable_mkldnn=False
                )
            except (TypeError, ValueError):
                _ocr_engine = PaddleOCR(lang="ch", enable_mkldnn=False)
        return _ocr_engine
    except Exception as exc:
        _ocr_error = str(exc)
        raise


def _collect_texts(node: Any, output: list[str]) -> None:
    """兼容 PaddleOCR 2.x / 3.x 各種回傳結構。"""
    if node is None:
        return

    if isinstance(node, dict):
        texts = node.get("rec_texts")
        if isinstance(texts, list):
            output.extend(str(item) for item in texts if isinstance(item, str))
            return
        for key in ("text", "rec_text"):
            value = node.get(key)
            if isinstance(value, str):
                output.append(value)
                return
        for value in node.values():
            _collect_texts(value, output)
        return

    if isinstance(node, (list, tuple)):
        # PaddleOCR 2.x: [box, (text, confidence)]
        if (
            len(node) == 2
            and isinstance(node[1], (list, tuple))
            and node[1]
            and isinstance(node[1][0], str)
        ):
            output.append(node[1][0])
            return
        for item in node:
            _collect_texts(item, output)
        return

    # PaddleOCR 3.x Result 物件
    result = getattr(node, "res", None)
    if isinstance(result, dict):
        _collect_texts(result, output)
        return
    if isinstance(result, (list, tuple)):
        _collect_texts(result, output)
        return

    try:
        payload = node.json
    except Exception:
        payload = None
    if isinstance(payload, dict):
        _collect_texts(payload, output)


def _clean_ocr_fragment(text: str) -> str:
    """修正 OCR 在同一偵測框內把數字拆開的情況（"4 86" -> "486"）。

    只在單一文字框內處理，不會把表格兩欄的數字黏在一起。
    """
    text = re.sub(r"(?<=\d)[ \t]+(?=\d)", "", text)
    return text.strip()


def _run_ocr_on_image(image_path: Path) -> list[str]:
    engine = _get_ocr_engine()

    if hasattr(engine, "predict"):
        result = engine.predict(str(image_path))
    elif hasattr(engine, "ocr"):
        try:
            result = engine.ocr(str(image_path), cls=True)
        except TypeError:
            result = engine.ocr(str(image_path))
    else:  # pragma: no cover
        raise RuntimeError("PaddleOCR 物件沒有 predict / ocr 方法")

    if isinstance(result, (str, bytes, dict)) or result is None:
        result = [result]
    elif not isinstance(result, (list, tuple)):
        try:
            result = list(result)  # PaddleOCR 3.x 可能回傳 generator
        except TypeError:
            result = [result]

    texts: list[str] = []
    _collect_texts(result, texts)
    cleaned = (_clean_ocr_fragment(text) for text in texts)
    return [text for text in cleaned if text]


def ocr_pdf(pdf_path: Path, dpi: int = 300, max_pages: int = 20) -> str:
    """把每頁轉 300 DPI PNG 後交給 PaddleOCR，回傳合併文字。"""
    fitz = _import_pymupdf()

    document = fitz.open(str(pdf_path))
    if len(document) > max_pages:
        document.close()
        raise ValueError(f"PDF 頁數超過上限（{max_pages} 頁）")
    pages: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="bill_ocr_") as temp_dir:
            for index, page in enumerate(document):
                png_path = Path(temp_dir) / f"page_{index + 1}.png"
                pixmap = page.get_pixmap(dpi=dpi)
                pixmap.save(str(png_path))
                pages.append("\n".join(_run_ocr_on_image(png_path)))
    finally:
        document.close()

    return normalize_text("\n".join(pages))


def extract_text(
    pdf_path: Path,
    enable_ocr: bool = True,
    min_chars: int = 50,
    max_pages: int = 20,
) -> ExtractionResult:
    """pdfplumber 優先；字數不足才啟用 OCR。"""
    text = ""
    notes: list[str] = []

    try:
        text = _extract_with_pdfplumber(pdf_path, max_pages)
    except ImportError:
        notes.append("pdfplumber 未安裝")
    except Exception as exc:
        notes.append(f"pdfplumber 錯誤：{exc}")

    count = _count_chars(text)
    if count >= min_chars:
        return ExtractionResult(text, count, "pdfplumber")

    if not enable_ocr:
        prefix = "；".join(notes)
        engine = "pdfplumber（字數不足，OCR 已停用）"
        return ExtractionResult(text, count, f"{prefix}；{engine}" if prefix else engine)

    if not is_ocr_available():
        prefix = "；".join(notes)
        engine = "OCR 未安裝（paddleocr），僅使用 pdfplumber"
        return ExtractionResult(text, count, f"{prefix}；{engine}" if prefix else engine)

    try:
        ocr_text = ocr_pdf(pdf_path, max_pages=max_pages)
    except Exception as exc:
        prefix = "；".join(notes)
        engine = f"OCR 失敗：{exc}"
        return ExtractionResult(text, count, f"{prefix}；{engine}" if prefix else engine)

    ocr_count = _count_chars(ocr_text)
    if ocr_count > count:
        return ExtractionResult(ocr_text, ocr_count, "PaddleOCR (300 DPI)", used_ocr=True)

    merged = ocr_text if ocr_count > count else text
    return ExtractionResult(
        merged,
        max(count, ocr_count),
        "pdfplumber + OCR（OCR 無明顯增益）",
        used_ocr=True,
    )
