#!/usr/bin/env python
"""本地 PDF 測試：不需要 Gmail / Google Sheets。

把加密或未加密的帳單 PDF 放進 ./test_samples/，執行：

    python test_local.py
    python test_local.py --save          # 保留解密後的 PDF 到 test_output/decrypted
    python test_local.py --dump-text     # 另存擷取文字到 test_output/text
    python test_local.py --no-ocr        # 停用 OCR
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from core.classifier import PropertyClassifier
from core.config import PROJECT_ROOT, load_settings
from core.logger import mask, render_table
from core.pdf_tools import decrypt_pdf, extract_text
from parsers import parse_bill

FIELDS = (
    "bill_type",
    "period",
    "billing_period",
    "user_id",
    "address",
    "usage",
    "amount",
    "due_date",
)

_REDACT_KEYS = {"user_id", "address"}


def _redact_for_print(value):
    """印出 payload 前遮罩 user_id/address（key 比對不分大小寫）。"""
    if isinstance(value, dict):
        return {
            key: ("***" if str(key).lower() in _REDACT_KEYS else _redact_for_print(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_for_print(item) for item in value]
    return value


def _configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="本地帳單 PDF 解析測試")
    parser.add_argument(
        "--dir",
        default="test_samples",
        help="測試 PDF 資料夾（預設 ./test_samples）",
    )
    parser.add_argument("--save", action="store_true", help="保留解密後的 PDF")
    parser.add_argument("--dump-text", action="store_true", help="另存擷取文字")
    parser.add_argument("--no-ocr", action="store_true", help="停用 PaddleOCR")
    parser.add_argument(
        "--min-year",
        type=int,
        default=2026,
        help="只處理指定年份（含）之後的帳單（預設 2026）",
    )
    parser.add_argument("--debug", action="store_true", help="發生例外時印出 traceback")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    _configure_stdout()

    try:
        settings = load_settings(require_google=False)
    except Exception as exc:
        print(f"[錯誤] {exc}", file=sys.stderr)
        return 2

    sample_dir = Path(args.dir).expanduser()
    if not sample_dir.is_absolute():
        sample_dir = (Path.cwd() / sample_dir).resolve()

    if not sample_dir.exists():
        print(f"[錯誤] 找不到資料夾：{sample_dir}")
        print("請建立 test_samples/ 並放入帳單 PDF。")
        return 2

    pdf_files = sorted(sample_dir.glob("*.pdf"))
    if not pdf_files:
        print(f"[錯誤] {sample_dir} 內沒有 PDF 檔。")
        return 2

    output_dir = PROJECT_ROOT / "test_output"
    if args.save:
        work_dir = output_dir / "decrypted"
    else:
        work_dir = output_dir / "_tmp_decrypted"
    work_dir.mkdir(parents=True, exist_ok=True)

    text_dir = output_dir / "text"
    if args.dump_text:
        text_dir.mkdir(parents=True, exist_ok=True)

    classifier = PropertyClassifier(settings.properties)

    print("=" * 70)
    print(f"測試資料夾：{sample_dir}")
    print(f"PDF 數量：{len(pdf_files)}")
    print(f"解密密碼：已設定 {len(settings.pdf_passwords)} 組（來源：{settings.password_source}）")
    print(f"年份限制：>= {args.min_year} 年")
    print(f"OCR：{'停用' if args.no_ocr else '啟用（僅在字數不足時使用）'}")
    print("=" * 70)

    success = 0
    failed = 0
    incomplete_total = 0
    summary_rows: list[list[str]] = []

    try:
        for index, pdf_path in enumerate(pdf_files, 1):
            print()
            print(f"[{index}/{len(pdf_files)}] {pdf_path.name}")
            print("-" * 70)

            decrypted_path = work_dir / pdf_path.name
            decrypt_result = decrypt_pdf(
                pdf_path,
                decrypted_path,
                settings.pdf_passwords,
                max_pages=settings.max_pdf_pages,
            )
            print(f"[解密] {decrypt_result.message}")

            if not decrypt_result.ok:
                failed += 1
                print("[結果] 失敗：無法解密")
                summary_rows.append([pdf_path.name, "-", "-", "-", "-", "-", "(解密失敗)", "失敗"])
                continue

            extraction = extract_text(
                decrypted_path,
                enable_ocr=not args.no_ocr,
                min_chars=settings.ocr_min_chars,
                max_pages=settings.max_pdf_pages,
            )
            print(f"[擷取] {extraction.engine}，{extraction.char_count} 字")

            if not extraction.text.strip():
                failed += 1
                print("[結果] 失敗：沒有可擷取的文字")
                summary_rows.append([pdf_path.name, "-", "-", "-", "-", "-", "(無文字)", "失敗"])
                continue

            record = parse_bill(extraction.text)
            property_info = classifier.classify(extraction.text)

            if record is None:
                failed += 1
                print("[結果] 失敗：無法辨識帳單類型")
                summary_rows.append([pdf_path.name, "-", "-", "-", "-", "-", "(無法辨識類型)", "失敗"])
                parse_payload = None
                raw_payload = None
                completeness = "0/8"
                planned = None
            else:
                success += 1
                filled = sum(
                    1 for name in FIELDS if getattr(record, name, None) not in (None, "")
                )
                incomplete_total += len(FIELDS) - filled
                completeness = f"{filled}/{len(FIELDS)}"
                parse_payload = record.to_dict()
                raw_payload = record.raw

                user_m = mask(record.user_id) if record.user_id else "-"
                usage_v = str(record.usage) if record.usage is not None else "-"
                amt_v = f"${record.amount:,}" if record.amount is not None else "-"
                due_v = record.due_date if record.due_date else "-"
                summary_rows.append([
                    record.bill_type,
                    record.period or "-",
                    user_m,
                    usage_v,
                    amt_v,
                    due_v,
                    mask(property_info["sheet_tab"], keep=2),
                    f"成功({completeness})",
                ])

                matched_count = len(property_info.get("matched_keywords") or [])
                print(
                    f"[類型] {record.bill_type}｜收費年月 {record.period or '?'}"
                    f"｜用戶 {mask(record.user_id) if record.user_id else '?'}"
                )
                print(
                    f"[分類] {mask(property_info['property_name'], keep=2)}"
                    f"（命中 {matched_count} 個關鍵字）"
                )
                planned = (
                    f"{settings.output_base_dir}/"
                    f"{property_info['folder_name']}/"
                    f"{record.period or '未知年月'}_{record.bill_type}.pdf"
                )
                print(f"[歸檔預覽] {planned}")
                print(f"[欄位完整度] {completeness}")

            if args.dump_text:
                text_file = text_dir / f"{pdf_path.stem}.txt"
                text_file.write_text(extraction.text, encoding="utf-8")
                print(
                    f"[警告] 文字檔含完整帳單個資，僅供本機排查；"
                    f"結束後請刪除 {text_file}。"
                )
                print(f"[文字] 已另存 {text_file}")

            payload = {
                "file": pdf_path.name,
                "decrypt": {
                    "ok": decrypt_result.ok,
                    "message": decrypt_result.message,
                    "password_index": decrypt_result.password_index,
                },
                "extraction": {
                    "engine": extraction.engine,
                    "char_count": extraction.char_count,
                    "used_ocr": extraction.used_ocr,
                },
                "parse": _redact_for_print(parse_payload),
                "raw": _redact_for_print(raw_payload),
                "classification": {
                    "property_name": mask(property_info.get("property_name"), keep=2),
                    "folder_name": mask(property_info.get("folder_name"), keep=2),
                    "sheet_tab": mask(property_info.get("sheet_tab"), keep=2),
                    "matched_keywords_count": len(
                        property_info.get("matched_keywords") or []
                    ),
                },
                "planned_archive": planned,
                "field_completeness": completeness,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
    finally:
        if not args.save:
            shutil.rmtree(work_dir, ignore_errors=True)

    print()
    print("=" * 70)
    print(f"測試完成：樣本 {len(pdf_files)}｜成功 {success}｜失敗 {failed}")
    if success:
        print(f"剩餘缺漏欄位總數：{incomplete_total}（0 表示全部欄位都抓到）")
    print("=" * 70)
    print()

    if summary_rows:
        headers = ["帳單類型", "收費年月", "用戶編號", "度數", "金額", "扣繳日", "目標分頁", "狀態"]
        print(render_table(headers, summary_rows))
        print()

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
