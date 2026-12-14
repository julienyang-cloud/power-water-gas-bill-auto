"""環境變數與全域設定。"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

logger = logging.getLogger("bills")


def restrict_file_permissions(path) -> None:
    """將機敏檔案限制為僅目前使用者可讀寫。

    Windows 使用 icacls 移除繼承並只授權目前使用者；POSIX 使用 chmod 600。
    失敗僅警告，不中斷主流程。
    """
    path = Path(path)
    if not path.exists():
        return

    if os.name == "nt":
        user = os.environ.get("USERNAME")
        if not user:
            return
        domain = os.environ.get("USERDOMAIN")
        principal = f"{domain}\\{user}" if domain else user
        try:
            result = subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:F"],
                check=False,
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                logger.warning("無法限縮 %s 的檔案權限（icacls exit %d）", path.name, result.returncode)
        except OSError as exc:
            logger.warning("無法限縮 %s 的檔案權限：%s", path.name, exc)
    else:
        try:
            os.chmod(path, 0o600)
        except OSError as exc:
            logger.warning("無法限縮 %s 的檔案權限：%s", path.name, exc)

# Google Sheet 欄位順序（8 欄：移除用戶編號與帳單地址）
SHEET_HEADERS = [
    "帳單類型",
    "收費年月",
    "計費期間",
    "實用度數",
    "應繳總金額",
    "預定扣繳日",
    "歸檔檔名",
    "處理時間",
]

UNCLASSIFIED_NAME = "未分類_待確認"
DEFAULT_LABEL = "已處理_已歸檔"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/spreadsheets",
]


KEYRING_SERVICE = "bill_automation"
KEYRING_KEY = "pdf_passwords"


def get_keyring_passwords() -> list[str]:
    """從 Windows 認證管理員 (Keyring) 讀取 PDF 密碼列表。"""
    try:
        import keyring

        val = keyring.get_password(KEYRING_SERVICE, KEYRING_KEY)
        if val:
            parts = [
                p.strip()
                for p in re.split(r"[,，;；\s\r\n]+", val.strip().strip('"').strip("'"))
                if p.strip()
            ]
            return parts
    except Exception as exc:
        # 不再靜默吞例外：讓使用者知道 Keyring 不可用而改用備援來源
        print(f"[警告] 讀取 Windows Keyring 失敗，將改用其他密碼來源：{exc}", file=sys.stderr)
    return []


def set_keyring_passwords(
    passwords: str | list[str], *, append: bool = False
) -> bool:
    """將 PDF 密碼寫入 Windows 認證管理員 (Keyring)。

    append=True 時會保留原有密碼並新增（重複者自動略過）；
    預設 False 為覆寫全部，請小心使用。
    """
    import keyring

    if isinstance(passwords, list):
        tokens = [str(p).strip().strip('"').strip("'") for p in passwords if str(p).strip()]
    else:
        tokens = [
            p.strip().strip('"').strip("'")
            for p in re.split(r"[,，;；\s\r\n]+", str(passwords).strip().strip('"').strip("'"))
            if p.strip()
        ]

    if append:
        existing = get_keyring_passwords()
        merged: list[str] = []
        for item in [*existing, *tokens]:
            if item not in merged:
                merged.append(item)
        tokens = merged

    val = ",".join(tokens)
    keyring.set_password(KEYRING_SERVICE, KEYRING_KEY, val)
    return True


def delete_keyring_passwords() -> bool:
    """從 Windows 認證管理員刪除 PDF 密碼。"""
    try:
        import keyring

        keyring.delete_password(KEYRING_SERVICE, KEYRING_KEY)
        return True
    except Exception:
        return False


@dataclass
class Settings:
    gmail_query: str = ""
    pdf_passwords: list[str] = field(default_factory=list)
    password_source: str = "未設定"
    output_base_dir: Path = Path("D:/Bills_Archive")
    google_sheet_id: str = ""
    credentials_file: Path = PROJECT_ROOT / "credentials.json"
    token_file: Path = PROJECT_ROOT / "token.json"
    temp_dir: Path = PROJECT_ROOT / "temp_downloads"
    log_dir: Path = PROJECT_ROOT / "logs"
    properties_file: Path = PROJECT_ROOT / "config" / "properties.json"
    properties: list[dict] = field(default_factory=list)
    label_name: str = DEFAULT_LABEL
    ocr_min_chars: int = 50
    min_year: int = 2026
    # 歸檔保留的文件種類：notice（通知單）/ receipt（繳費憑證）/ both（兩者）
    archive_doc_kind: str = "notice"
    # 啟動時清除 temp_downloads 中超過此時數的 PDF（0 = 停用）
    temp_max_age_hours: int = 24
    # 下載附件與 PDF 解析的資源上限（防惡意/異常 PDF 資源耗盡）
    max_attachment_mb: int = 25
    max_pdf_pages: int = 20
    max_attachments_per_message: int = 10
    # 日誌保留天數（0 = 不清理）
    log_retention_days: int = 60


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _env_path(name: str, default: Path) -> Path:
    raw = _env(name)
    return Path(raw).expanduser() if raw else default


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _load_properties(path: Path) -> list[dict]:
    if not path.exists():
        example_path = path.with_suffix(".json.example")
        hint = ""
        if example_path.exists():
            hint = f"\n可參考或複製範本：copy {example_path} {path}"
        raise FileNotFoundError(
            f"找不到物件對照表：{path}\n"
            f"請確認 config/properties.json 存在，或設定 PROPERTIES_FILE。{hint}"
        )
    with open(path, "r", encoding="utf-8") as handle:
        try:
            data = json.load(handle)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{path} 不是合法的 JSON：第 {exc.lineno} 行第 {exc.colno} 欄（{exc.msg}）\n"
                "常見原因：項目之間漏了逗號、多了結尾逗號，或引號未成對。\n"
                "可把整份內容貼到 https://jsonlint.com/ 檢查。"
            ) from exc
    if not isinstance(data, list):
        raise ValueError(f"{path} 內容必須是 JSON 陣列。")
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"{path} 第 {index + 1} 筆不是物件。")
        if not item.get("property_name"):
            raise ValueError(f"{path} 第 {index + 1} 筆缺少 property_name。")
        item.setdefault("keywords", [])
        item.setdefault("folder_name", item["property_name"])
        item.setdefault("sheet_tab", item["property_name"])
    return data


def load_settings(
    require_google: bool = True,
    min_year: int | None = None,
) -> Settings:
    """讀取 Windows Keyring / .env 與 properties.json。

    密碼載入優先順序：
      1. Windows Keyring（安全存放於 Windows 認證管理員）
      2. .env 的 PDF_PASSWORDS

    require_google=False 時只檢查解密所需的設定（給 test_local.py 用）。
    """
    missing: list[str] = []

    gmail_query = _env("GMAIL_QUERY")
    google_sheet_id = _env("GOOGLE_SHEET_ID")
    output_raw = _env("OUTPUT_BASE_DIR")

    if require_google and not gmail_query:
        missing.append("GMAIL_QUERY")
    if require_google and not google_sheet_id:
        missing.append("GOOGLE_SHEET_ID")
    if require_google and not output_raw:
        missing.append("OUTPUT_BASE_DIR")

    if missing:
        raise ValueError(
            "缺少必要環境變數：" + "、".join(missing)
            + "\n請複製 .env.example 為 .env 並填入內容。"
        )

    # 1. 優先從 Windows Keyring 取得密碼
    passwords = get_keyring_passwords()
    password_source = "Windows Keyring"

    # 2. Keyring 沒有才退回讀取 .env
    if not passwords:
        password_raw = _env("PDF_PASSWORDS").strip().strip('"').strip("'")
        passwords = [
            part.strip()
            for part in re.split(r"[,，]", password_raw)
            if part.strip()
        ]
        if passwords:
            password_source = ".env"
            print(
                f"[警告] 目前使用 .env 的 PDF_PASSWORDS 明文備援（已載入 {len(passwords)} 組）。"
                "建議改用 Windows Keyring：執行 .\\set_password.cmd",
                file=sys.stderr,
            )
        else:
            password_source = "未設定"

    properties_path = _env_path("PROPERTIES_FILE", PROJECT_ROOT / "config" / "properties.json")
    properties = _load_properties(properties_path)

    # 年份限制（預設 2026）
    effective_min_year = min_year if min_year is not None else _env_int("MIN_BILL_YEAR", 2026)

    archive_doc_kind = (_env("ARCHIVE_DOC_KIND") or "notice").lower()
    if archive_doc_kind not in {"notice", "receipt", "both"}:
        archive_doc_kind = "notice"

    temp_max_age_hours = _env_int("TEMP_MAX_AGE_HOURS", 24)
    if temp_max_age_hours < 0:
        temp_max_age_hours = 0

    max_attachment_mb = max(1, _env_int("MAX_ATTACHMENT_MB", 25))
    max_pdf_pages = max(1, _env_int("MAX_PDF_PAGES", 20))
    max_attachments_per_message = max(1, _env_int("MAX_ATTACHMENTS_PER_MESSAGE", 10))
    log_retention_days = _env_int("LOG_RETENTION_DAYS", 60)
    if log_retention_days < 0:
        log_retention_days = 0

    credentials_path = _env_path("GOOGLE_CREDENTIALS_FILE", PROJECT_ROOT / "credentials.json")
    token_path = _env_path("GOOGLE_TOKEN_FILE", PROJECT_ROOT / "token.json")
    temp_path = _env_path("TEMP_DOWNLOAD_DIR", PROJECT_ROOT / "temp_downloads")
    log_path = _env_path("LOG_DIR", PROJECT_ROOT / "logs")

    # 機敏檔案每次載入都限縮權限（不僅 credentials，token/.env/properties 亦同）
    for sensitive_path in (PROJECT_ROOT / ".env", properties_path, credentials_path, token_path):
        restrict_file_permissions(sensitive_path)

    settings = Settings(
        gmail_query=gmail_query,
        pdf_passwords=passwords,
        password_source=password_source,
        output_base_dir=Path(output_raw).expanduser() if output_raw else Path("D:/Bills_Archive"),
        google_sheet_id=google_sheet_id,
        credentials_file=credentials_path,
        token_file=token_path,
        temp_dir=temp_path,
        log_dir=log_path,
        properties_file=properties_path,
        properties=properties,
        label_name=_env("PROCESSED_LABEL") or DEFAULT_LABEL,
        ocr_min_chars=_env_int("OCR_MIN_CHARS", 50),
        min_year=effective_min_year,
        archive_doc_kind=archive_doc_kind,
        temp_max_age_hours=temp_max_age_hours,
        max_attachment_mb=max_attachment_mb,
        max_pdf_pages=max_pdf_pages,
        max_attachments_per_message=max_attachments_per_message,
        log_retention_days=log_retention_days,
    )
    return settings
