"""歸檔：依分類結果搬移 PDF 並重新命名。

同一期帳單通常會收到兩種 PDF：
  - 通知單（扣款前寄出，含金額、度數、預定扣繳日）
  - 繳費憑證 / 收執聯（扣款後寄出，僅為付款證明）

預設只保留通知單（keep="notice"），避免歸檔資料夾出現重複檔案；
若通知單尚未歸檔，仍會先保留憑證，等通知單到了再自動取代。
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

DOC_KIND_NOTICE = "notice"
DOC_KIND_RECEIPT = "receipt"
DOC_KIND_UNKNOWN = "unknown"

DOC_KIND_LABELS = {
    DOC_KIND_NOTICE: "通知單",
    DOC_KIND_RECEIPT: "繳費憑證/收執聯",
    DOC_KIND_UNKNOWN: "未判定",
}

# 先判斷「憑證/收據」，再判斷「通知」，避免通知單上的「收據號碼」誤判。
_RECEIPT_MARKERS = (
    "收執聯",
    "繳費憑證",
    "電子收據",
    "繳費證明",
    "paymentreceipt",
)
_NOTICE_MARKERS = (
    "轉帳代繳通知單",
    "電費通知",
    "水費電子通知",
    "帳單通知",
    "繳費通知",
    "billnotice",
)


def detect_doc_kind(text: str) -> str:
    """依 PDF 標題區判斷文件種類：通知單或繳費憑證/收執聯。

    只檢查前幾行，避免帳單內文偶爾出現的「繳費憑證」字樣造成誤判。
    """
    if not text:
        return DOC_KIND_UNKNOWN
    lines = [line for line in text.splitlines() if line.strip()]
    head = re.sub(r"\s+", "", "\n".join(lines[:5])).lower()
    if any(marker in head for marker in _RECEIPT_MARKERS):
        return DOC_KIND_RECEIPT
    if any(marker in head for marker in _NOTICE_MARKERS):
        return DOC_KIND_NOTICE
    return DOC_KIND_UNKNOWN


def safe_filename(name: str, max_length: int = 120) -> str:
    """移除 Windows 不允許的字元，並避開保留名稱。"""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name))
    cleaned = cleaned.strip(" .")
    cleaned = cleaned[:max_length].strip(" .")
    if not cleaned:
        return "untitled"
    if cleaned.upper() in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def build_archive_path(
    base_dir: Path,
    folder_name: str,
    period: str | None,
    bill_type: str,
) -> Path:
    folder = Path(base_dir) / safe_filename(folder_name)
    filename = f"{safe_filename(period or '未知年月')}_{safe_filename(bill_type)}.pdf"
    return folder / filename


def _assert_within_base(base_dir: Path, target: Path) -> None:
    """確保目標路徑正規化後仍位於歸檔根目錄內（防路徑遍歷）。"""
    base = Path(base_dir).resolve()
    resolved = Path(target).resolve()
    if not resolved.is_relative_to(base):
        raise ValueError(f"歸檔路徑超出允許的根目錄：{resolved}")


def _unique_path(target: Path) -> Path:
    """檔名已存在時依序加上 _2、_3…"""
    if not target.exists():
        return target
    counter = 2
    while True:
        candidate = target.with_name(f"{target.stem}_{counter}{target.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class ArchiveResult:
    """歸檔結果。path 為 None 代表未寫入檔案。"""

    path: Path | None
    action: str  # archived / replaced / skipped_duplicate / skipped_receipt / skipped_unknown


def archive_pdf(
    source: Path,
    base_dir: Path,
    folder_name: str,
    period: str | None,
    bill_type: str,
    *,
    doc_kind: str = DOC_KIND_UNKNOWN,
    keep: str = "notice",
) -> ArchiveResult:
    """搬移 PDF 到 {base_dir}/{folder_name}/{period}_{bill_type}.pdf。

    keep="notice"  只保留通知單；憑證只在該期尚無檔案時暫存。
    keep="receipt" 只保留繳費憑證；通知單只在該期尚無檔案時暫存。
    keep="both"    兩種都保留，檔名衝突時加 _2、_3。
    """
    source = Path(source)
    if not source.exists():
        raise FileNotFoundError(f"要歸檔的檔案不存在：{source}")

    target = build_archive_path(base_dir, folder_name, period, bill_type)
    # 先確認路徑未跳脫根目錄，再建立資料夾
    _assert_within_base(base_dir, target)
    target.parent.mkdir(parents=True, exist_ok=True)

    if target.exists():
        # 內容完全相同：不重複歸檔
        if _sha256(source) == _sha256(target):
            return ArchiveResult(None, "skipped_duplicate")

        if keep == "notice":
            if doc_kind == DOC_KIND_RECEIPT:
                return ArchiveResult(None, "skipped_receipt")
            if doc_kind == DOC_KIND_NOTICE:
                os.replace(source, target)
                return ArchiveResult(target, "replaced")
            return ArchiveResult(None, "skipped_unknown")

        if keep == "receipt":
            if doc_kind == DOC_KIND_NOTICE:
                return ArchiveResult(None, "skipped_receipt")
            if doc_kind == DOC_KIND_RECEIPT:
                os.replace(source, target)
                return ArchiveResult(target, "replaced")
            return ArchiveResult(None, "skipped_unknown")

        target = _unique_path(target)

    shutil.move(str(source), str(target))
    return ArchiveResult(target, "archived")
