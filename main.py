#!/usr/bin/env python
"""房東水電瓦斯帳單自動化主流程。

Step 1  Gmail 搜尋並下載 PDF 附件
Step 2  PDF 解密（pikepdf / pymupdf 雙引擎，密碼讀取自 Windows Keyring 或 .env）
Step 3  pdfplumber 擷取文字，必要時以 PaddleOCR 備援
Step 4  水 / 電 / 瓦斯專用解析器（支援年份篩選，預設 >= 2026）
Step 5  依物件關鍵字與地址分類歸檔（預設每期只留通知單，不重複存繳費憑證）
Step 6  寫入 Google Sheet 獨立分頁（去重；dry-run 模式亦會寫入試算表以便驗證）
Step 7  加上「已處理_已歸檔」標籤並清除暫存檔（含失敗案例；dry-run 不搬檔、不貼標籤）
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.archiver import DOC_KIND_LABELS, archive_pdf, detect_doc_kind
from core.classifier import PropertyClassifier
from core.config import (
    delete_keyring_passwords,
    get_keyring_passwords,
    load_settings,
    set_keyring_passwords,
)
from core.gmail_client import GmailClient
from core.google_auth import get_credentials
from core.logger import mask, render_table, setup_logger
from core.pdf_tools import ExtractionResult, decrypt_pdf, extract_text
from core.sheets_client import SheetsClient
from parsers import parse_bill
from parsers.base import BillRecord


class ProcessingError(Exception):
    """單一 PDF 無法完成處理時拋出。"""


@dataclass
class ProcessOutcome:
    record: BillRecord | None
    property: dict | None
    archive_path: Path | None
    sheet_status: str  # appended / duplicate / skipped_year / skipped_no_sheet / dry_run / failed
    decrypted_path: Path | None
    extraction: ExtractionResult | None
    note: str = ""


def _configure_stdout() -> None:
    """Windows 主控台改用 UTF-8，避免中文輸出變亂碼。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def purge_stale_temp_files(temp_dir: Path, max_age_hours: int, logger) -> int:
    """刪除 temp_downloads 中超過指定時數的 PDF。

    避免程式異常中斷（例如斷電、被強制關閉）後，解密後的個資 PDF 長期殘留。
    max_age_hours <= 0 時停用。
    """
    if max_age_hours <= 0:
        return 0

    cutoff = time.time() - max_age_hours * 3600
    removed = 0
    for path in Path(temp_dir).glob("*.pdf"):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError as exc:
            logger.warning("無法清除過期暫存檔 %s：%s", path.name, exc)

    if removed:
        logger.info("已清除 %d 份過期暫存 PDF（超過 %d 小時）", removed, max_age_hours)
    return removed


_INSTANCE_LOCK_HANDLE = None


def _acquire_single_instance_lock(temp_dir: Path) -> bool:
    """取得單一實例鎖，避免手動與排程並行造成暫存/歸檔競態。

    鎖定 handle 保存在全域，程序結束時由 OS 自動釋放。
    """
    global _INSTANCE_LOCK_HANDLE
    lock_path = Path(temp_dir) / ".bill_automation.lock"
    try:
        handle = open(lock_path, "a+", encoding="utf-8")
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        try:
            handle.close()  # type: ignore[name-defined]
        except Exception:
            pass
        return False
    _INSTANCE_LOCK_HANDLE = handle
    return True


def check_bill_year(
    record: BillRecord,
    min_year: int = 2026,
    exact_year: int | None = None,
) -> tuple[bool, int | None, str]:
    """檢驗帳單年份。若早於 min_year 或與 exact_year 不符則回傳 False。"""
    bill_year: int | None = None

    # 1. 優先從收費年月 (YYYY-MM) 取得
    if record.period:
        try:
            bill_year = int(record.period.split("-")[0])
        except (ValueError, IndexError):
            pass

    # 2. 次從計費期間取得（可能包含民國年，例如 115/08/01 或 1150604）
    if bill_year is None and record.billing_period:
        m = re.search(r"(\d{2,3})[/\-.]", record.billing_period)
        if m:
            y = int(m.group(1))
            if 1 <= y <= 200:
                bill_year = y + 1911

    if bill_year is None:
        return True, None, "無法判定年份（放行）"

    if exact_year is not None and bill_year != exact_year:
        return False, bill_year, f"收費年份為 {bill_year}，與指定年份 {exact_year} 不符"

    if min_year is not None and bill_year < min_year:
        return False, bill_year, f"收費年份為 {bill_year}（早於 {min_year} 年，依設定略過）"

    return True, bill_year, f"符合年份限制（{bill_year} 年）"


def optimize_gmail_query(query: str, min_year: int | None) -> str:
    """若 Gmail query 未指定 after:，且設定了 min_year，自動補上起始時間。"""
    if not min_year or "after:" in query.lower():
        return query
    # 預留半個月以防 1 月份帳單於 12 月底提前寄出
    cutoff = f"{min_year - 1}/12/15"
    return f"({query}) after:{cutoff}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Gmail 帳單自動化：下載 → 解密 → 解析 → 分類 → 歸檔 → 寫入 Google Sheet",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=20,
        help="最多處理幾封郵件（預設 20；0 表示不限）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="dry-run 測試模式：寫入 Google 試算表並預覽歸檔路徑，但不搬動檔案、不貼 Gmail 標籤",
    )
    parser.add_argument(
        "--no-sheet",
        action="store_true",
        help="不寫入 Google 試算表（僅純本機測試）",
    )
    parser.add_argument(
        "--no-archive",
        action="store_true",
        help="不複製 PDF 至歸檔目錄",
    )
    parser.add_argument(
        "--min-year",
        type=int,
        default=2026,
        help="只處理指定年份（含）之後的帳單（預設 2026 年，2026 年以前將略過）",
    )
    parser.add_argument(
        "--year",
        type=int,
        default=None,
        help="只處理指定特定年份的帳單（如 2026）",
    )
    parser.add_argument(
        "--scheduled",
        action="store_true",
        help="排程模式執行（檢查執行週期與防重複保護）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="排程模式強制執行，忽略日期檢核",
    )
    parser.add_argument("--no-ocr", action="store_true", help="停用 PaddleOCR 備援")
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="保留 temp_downloads 暫存檔（預設每次執行結束都會刪除，含失敗案例）",
    )
    parser.add_argument("--query", default=None, help="覆寫 .env 的 GMAIL_QUERY")
    parser.add_argument("--quiet", action="store_true", help="只顯示警告與錯誤")
    parser.add_argument("--debug", action="store_true", help="發生錯誤時印出完整 traceback")
    parser.add_argument(
        "--set-password",
        action="store_true",
        help="互動式新增 PDF 解密密碼至 Windows 認證管理員 (Keyring)，不會覆蓋原有密碼",
    )
    parser.add_argument(
        "--replace-password",
        action="store_true",
        help="搭配 --set-password 使用，改為覆寫全部密碼",
    )
    parser.add_argument(
        "--show-password",
        action="store_true",
        help="查看 Windows 認證管理員密碼狀態",
    )
    return parser.parse_args(argv)


def process_pdf(
    pdf_path: Path,
    settings,
    classifier: PropertyClassifier,
    sheets: SheetsClient | None,
    logger,
    *,
    dry_run: bool,
    no_archive: bool,
    enable_ocr: bool,
    min_year: int = 2026,
    exact_year: int | None = None,
    decrypted_path: Path | None = None,
) -> ProcessOutcome:
    """處理單一 PDF：解密 → 擷取 → 解析 → 年份檢查 → 分類 → 歸檔 → 寫表。"""
    decrypted = (
        Path(decrypted_path)
        if decrypted_path is not None
        else pdf_path.with_name(f"dec_{secrets.token_hex(4)}_{pdf_path.name}")
    )

    decrypt_result = decrypt_pdf(
        pdf_path, decrypted, settings.pdf_passwords, max_pages=settings.max_pdf_pages
    )
    if not decrypt_result.ok:
        logger.info("  ├─ [解密] ✗ %s", decrypt_result.message)
        raise ProcessingError(decrypt_result.message)
    logger.info("  ├─ [解密] ✓ %s", decrypt_result.message)

    extraction = extract_text(
        decrypted,
        enable_ocr=enable_ocr,
        min_chars=settings.ocr_min_chars,
        max_pages=settings.max_pdf_pages,
    )
    if not extraction.text.strip():
        logger.info("  ├─ [擷取] ✗ 沒有可擷取的文字（可能是掃描件且 OCR 未啟用）")
        raise ProcessingError("無法從 PDF 取得任何文字")
    logger.info("  ├─ [擷取] ✓ %s（%d 字）", extraction.engine, extraction.char_count)

    record = parse_bill(extraction.text)
    if record is None:
        logger.info("  ├─ [解析] ✗ 無法辨識帳單類型（水費 / 電費 / 瓦斯費）")
        raise ProcessingError("無法辨識帳單類型")

    usage_str = f"{record.usage} 度" if record.usage is not None else "(無度數)"
    amount_str = f"${record.amount:,}" if record.amount is not None else "(無金額)"
    logger.info(
        "  ├─ [解析] ✓ %s ｜ 收費 %s ｜ 用戶 %s ｜ %s ｜ %s",
        record.bill_type,
        record.period or "未知",
        mask(record.user_id),
        usage_str,
        amount_str,
    )

    # 年份篩選（例如只處理 2026 年，2026 年以前略過）
    is_year_ok, bill_year, year_msg = check_bill_year(
        record, min_year=min_year, exact_year=exact_year
    )
    if not is_year_ok:
        logger.info("  ├─ [年份略過] ⚠ %s", year_msg)
        return ProcessOutcome(
            record=record,
            property=None,
            archive_path=None,
            sheet_status="skipped_year",
            decrypted_path=decrypted,
            extraction=extraction,
            note=year_msg,
        )

    property_info = classifier.classify(extraction.text)
    # 日誌不寫出比對關鍵字原文（可能含地址/帳號片段），僅記物件遮罩與命中數量
    logger.info(
        "  ├─ [分類] ✓ %s（命中 %d 個關鍵字）",
        mask(property_info["property_name"], keep=2),
        len(property_info.get("matched_keywords") or []),
    )

    missing = [
        name
        for name in ("period", "billing_period", "user_id", "amount", "due_date")
        if getattr(record, name) in (None, "")
    ]
    if missing:
        logger.warning("  ├─ [欄位缺漏] ⚠ 未抓取欄位: %s", "、".join(missing))

    # 歸檔處理（dry-run 只預覽，不搬動檔案，避免重複歸檔）
    archive_path = None
    canonical_name = f"{record.period or '未知年月'}_{record.bill_type}.pdf"
    relative_name = f"{property_info['folder_name']}/{canonical_name}"
    display_name = Path(relative_name).name  # 日誌只記檔名，不寫物件資料夾（地址）

    if dry_run or no_archive:
        logger.info("  ├─ [歸檔預覽] ⚡ %s（未搬動檔案）", display_name)
    else:
        doc_kind = detect_doc_kind(extraction.text)
        result = archive_pdf(
            decrypted,
            settings.output_base_dir,
            property_info["folder_name"],
            record.period,
            record.bill_type,
            doc_kind=doc_kind,
            keep=settings.archive_doc_kind,
        )
        archive_path = result.path

        if result.action == "archived":
            logger.info(
                "  ├─ [歸檔] ✓ %s（%s）",
                archive_path.name if archive_path else display_name,
                DOC_KIND_LABELS.get(doc_kind, doc_kind),
            )
        elif result.action == "replaced":
            logger.info(
                "  ├─ [歸檔] ✓ %s（以通知單取代先前的憑證）",
                archive_path.name if archive_path else display_name,
            )
        elif result.action == "skipped_duplicate":
            logger.info("  ├─ [歸檔] ⊘ 內容相同，已存在 %s", display_name)
        elif result.action == "skipped_receipt":
            logger.info("  ├─ [歸檔] ⊘ 略過繳費憑證（每期只保留通知單）")
        else:
            logger.info("  ├─ [歸檔] ⊘ 已有同檔名檔案，略過（%s）", display_name)

    # 寫入 Google 試算表（dry-run 亦會進入試算表以便檢查）
    sheet_status = "skipped_no_sheet"
    if sheets is not None:
        sheet_status = sheets.append_record(
            property_info["sheet_tab"], record, relative_name
        )
        if sheet_status == "duplicate":
            logger.info(
                "  ├─ [試算表] ⚠ 分頁「%s」已有相同紀錄（去重略過）",
                mask(property_info["sheet_tab"], keep=2),
            )
        else:
            tag = " [dry-run]" if dry_run else ""
            logger.info(
                "  ├─ [試算表] ✓ 已寫入分頁「%s」%s",
                mask(property_info["sheet_tab"], keep=2),
                tag,
            )
    else:
        logger.info("  ├─ [試算表] - 略過寫入（已指定 --no-sheet）")

    return ProcessOutcome(
        record=record,
        property=property_info,
        archive_path=archive_path,
        sheet_status=sheet_status,
        decrypted_path=decrypted,
        extraction=extraction,
        note="",
    )


def handle_keyring_cli(args) -> int | None:
    """處理 --set-password 或 --show-password 捷徑指令。"""
    if args.show_password:
        pwds = get_keyring_passwords()
        if pwds:
            print(f"Windows Keyring 目前已儲存 {len(pwds)} 組密碼：")
            for idx, pwd in enumerate(pwds, 1):
                print(f"  [{idx}] {mask(pwd, keep=2)}")
        else:
            print("Windows Keyring 目前未儲存任何密碼。")
        return 0

    if args.set_password:
        import getpass

        print("請輸入 PDF 解密密碼（多組以逗號分隔）：")
        val = getpass.getpass("密碼：").strip()
        if val:
            set_keyring_passwords(val, append=not args.replace_password)
            print("✓ 密碼已新增至 Windows 認證管理員 (Keyring)。")
            return 0
        else:
            print("未輸入密碼。")
            return 1

    return None


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    _configure_stdout()

    keyring_ret = handle_keyring_cli(args)
    if keyring_ret is not None:
        return keyring_ret

    # 排程防呆檢核（依 AGENTS.md 建議）
    if args.scheduled and not args.force:
        now = datetime.now()
        # 雙月自動排程建議於每月 20 號後執行，以確保當月帳單已全數寄達
        if now.day < 15:
            print(f"[排程保護] 今日為 {now.day} 號，月中前帳單通常尚未寄達。若需立即執行請加 --force。")
            return 0

    try:
        settings = load_settings(
            require_google=not args.no_sheet,
            min_year=args.year if args.year is not None else args.min_year,
        )
    except Exception as exc:
        print(f"[錯誤] {exc}", file=sys.stderr)
        return 2

    if args.query:
        settings.gmail_query = args.query

    logger = setup_logger(
        settings.log_dir,
        verbose=not args.quiet,
        retention_days=settings.log_retention_days,
    )

    mode_desc = "dry-run（寫入試算表預覽，不搬檔、不貼 Gmail 標籤）" if args.dry_run else "正式執行（寫入試算表、歸檔、加上 Gmail 標籤）"
    year_filter_desc = f"= {args.year} 年" if args.year else f">= {settings.min_year} 年（{settings.min_year} 年以前略過）"

    logger.info("======================================================================")
    logger.info("  ⚡ 房東水電瓦斯帳單自動化處理")
    logger.info("======================================================================")
    logger.info("  執行模式  : %s", mode_desc)
    logger.info("  年份篩選  : %s", year_filter_desc)
    logger.info("  歸檔目錄  : %s", settings.output_base_dir)
    logger.info("  密碼來源  : %s（已載入 %d 組）", settings.password_source, len(settings.pdf_passwords))
    if not args.no_sheet and settings.google_sheet_id:
        sheet_id_display = (
            "***" + settings.google_sheet_id[-4:]
            if len(settings.google_sheet_id) >= 4
            else "***"
        )
        logger.info("  試算表 ID : %s", sheet_id_display)
    logger.info("======================================================================")

    try:
        settings.temp_dir.mkdir(parents=True, exist_ok=True)
        purge_stale_temp_files(settings.temp_dir, settings.temp_max_age_hours, logger)
        if not _acquire_single_instance_lock(settings.temp_dir):
            logger.error("偵測到另一個 bill automation 實例正在執行，結束以避免暫存/歸檔競態。")
            return 3
        if not args.no_archive:
            try:
                settings.output_base_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise OSError(
                    f"無法建立歸檔目錄「{settings.output_base_dir}」：{exc}\n"
                    f"若本機沒有該磁碟機（例如本機僅有 C: 槽），請至 .env 修改 OUTPUT_BASE_DIR（例如 C:/Bills_Archive）。"
                ) from exc

        classifier = PropertyClassifier(settings.properties)
        credentials = get_credentials(settings)
        gmail = GmailClient(
            credentials,
            settings.label_name,
            max_attachment_bytes=settings.max_attachment_mb * 1024 * 1024,
            max_attachments_per_message=settings.max_attachments_per_message,
        )
        gmail.ensure_label()
        sheets = None if args.no_sheet else SheetsClient(credentials, settings.google_sheet_id)
    except Exception as exc:
        logger.error("初始化失敗：%s", exc)
        if args.debug:
            logger.debug(traceback.format_exc())
        return 2

    # 自動最佳化 Gmail 搜尋條件，避免一次拉回 2026 以前的過期信件
    effective_query = optimize_gmail_query(settings.gmail_query, settings.min_year)
    limit = None if args.limit is None or args.limit <= 0 else args.limit
    logger.info("Gmail 搜尋：%s", effective_query)

    try:
        message_ids = gmail.search_message_ids(effective_query, limit)
    except Exception as exc:
        logger.error("Gmail 搜尋失敗：%s", exc)
        if args.debug:
            logger.debug(traceback.format_exc())
        return 2

    logger.info("找到 %d 封待處理郵件\n", len(message_ids))

    stats = {
        "messages": len(message_ids),
        "total_bills": 0,
        "ok": 0,
        "duplicate": 0,
        "skipped_year": 0,
        "failed": 0,
        "no_attachment": 0,
        "labeled": 0,
    }
    summary_rows: list[list[str]] = []

    for index, message_id in enumerate(message_ids, 1):
        logger.info("┌─ [%d/%d] 郵件 ID: %s ─────────────────────────────────────────", index, len(message_ids), message_id)

        try:
            pdf_files = gmail.download_pdf_attachments(message_id, settings.temp_dir)
        except Exception as exc:
            logger.error("  下載失敗：%s", exc)
            if args.debug:
                logger.debug(traceback.format_exc())
            stats["failed"] += 1
            summary_rows.append(["-", "-", "-", "-", "-", "-", "(郵件下載失敗)", "失敗"])
            logger.info("└─────────────────────────────────────────────────────────────\n")
            continue

        if not pdf_files:
            logger.warning("  沒有 PDF 附件，略過（不貼標籤）")
            stats["no_attachment"] += 1
            logger.info("└─────────────────────────────────────────────────────────────\n")
            continue

        message_all_ok = True
        decrypted_files: list[Path] = []

        for pdf_path in pdf_files:
            stats["total_bills"] += 1
            logger.info("  [附件] %s（%.1f KB）", pdf_path.name, pdf_path.stat().st_size / 1024)
            dec_path = pdf_path.with_name(f"dec_{secrets.token_hex(4)}_{pdf_path.name}")
            decrypted_files.append(dec_path)

            try:
                outcome = process_pdf(
                    pdf_path,
                    settings,
                    classifier,
                    sheets,
                    logger,
                    dry_run=args.dry_run,
                    no_archive=args.no_archive,
                    enable_ocr=not args.no_ocr,
                    min_year=settings.min_year,
                    exact_year=args.year,
                    decrypted_path=dec_path,
                )

                rec = outcome.record
                user_masked = mask(rec.user_id) if rec and rec.user_id else "-"
                usage_val = str(rec.usage) if rec and rec.usage is not None else "-"
                amount_val = f"${rec.amount:,}" if rec and rec.amount is not None else "-"
                due_val = rec.due_date if rec and rec.due_date else "-"
                tab_name = (
                    mask(outcome.property["sheet_tab"], keep=2) if outcome.property else "(略過)"
                )
                b_type = rec.bill_type if rec else "-"
                b_period = rec.period if rec and rec.period else "-"

                if outcome.sheet_status == "skipped_year":
                    stats["skipped_year"] += 1
                    status_desc = "略過(<2026)"
                elif outcome.sheet_status == "duplicate":
                    stats["duplicate"] += 1
                    status_desc = "重複略過"
                else:
                    stats["ok"] += 1
                    status_desc = "成功"

                summary_rows.append([
                    b_type,
                    b_period,
                    user_masked,
                    usage_val,
                    amount_val,
                    due_val,
                    tab_name,
                    status_desc,
                ])

            except Exception as exc:
                message_all_ok = False
                stats["failed"] += 1
                logger.error("  處理失敗：%s", exc)
                if args.debug:
                    logger.debug(traceback.format_exc())
                summary_rows.append(["-", "-", "-", "-", "-", "-", "(處理失敗)", "失敗"])

        # Gmail 標籤處理：僅在非 dry-run 且該郵件所有附件成功時才打標籤
        if not args.dry_run and message_all_ok:
            try:
                gmail.mark_processed(message_id)
                stats["labeled"] += 1
                logger.info("  └─ [Gmail] ✓ 已加上標籤「%s」", settings.label_name)
            except Exception as exc:
                message_all_ok = False
                logger.error("  └─ [Gmail] ✗ 加標籤失敗：%s", exc)
                if args.debug:
                    logger.debug(traceback.format_exc())
        elif args.dry_run and message_all_ok:
            logger.info("  └─ [Gmail] ⚡ [dry-run] 標籤保留未貼（信件保留於收件匣，供後續正式執行）")

        # 暫存檔清理：不論成功或失敗都清除，避免解密後的個資 PDF 殘留
        if args.keep_temp:
            logger.info("  暫存檔保留於 %s（--keep-temp）", settings.temp_dir)
        else:
            for path in [*pdf_files, *decrypted_files]:
                try:
                    if path.exists():
                        path.unlink()
                except OSError as exc:
                    logger.warning("  無法刪除暫存檔 %s：%s", path.name, exc)

        logger.info("└─────────────────────────────────────────────────────────────\n")

    # 執行摘要報告
    logger.info("======================================================================")
    logger.info("                       執行摘要報告")
    logger.info("======================================================================")
    logger.info("  郵件總數   : %d 封", stats["messages"])
    logger.info("  帳單總數   : %d 份", stats["total_bills"])
    logger.info("  成功處理   : %d 份", stats["ok"])
    logger.info("  重複略過   : %d 份", stats["duplicate"])
    logger.info("  年份略過   : %d 份（非 2026 年）", stats["skipped_year"])
    logger.info("  處理失敗   : %d 份", stats["failed"])
    logger.info("  Gmail 標記 : %d 封%s", stats["labeled"], "（dry-run 模式保留未標記）" if args.dry_run else "")
    logger.info("")

    if summary_rows:
        headers = ["帳單類型", "收費年月", "用戶編號", "度數", "金額", "扣繳日", "目標分頁", "狀態"]
        table_output = render_table(headers, summary_rows)
        for line in table_output.splitlines():
            logger.info("  %s", line)
        logger.info("")

    logger.info("  日誌已寫入 : %s", settings.log_dir / f"run_{datetime.now():%Y%m%d}.log")
    logger.info("======================================================================")

    return 1 if stats["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
