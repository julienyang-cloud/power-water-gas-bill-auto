"""Google Sheets：每個物件一個獨立分頁，寫入帳單明細並避免重複。"""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime
from typing import Any

import gspread

from core.config import SHEET_HEADERS
from parsers.base import BillRecord

logger = logging.getLogger("bills")

_DASH_VARIANTS = re.compile(r"[~～至－–—]")

# 試算表公式注入防護：以這些字元開頭（忽略前導空白）的文字不應被當成公式執行
_FORMULA_PREFIXES = ("=", "+", "-", "@", "|")


class SheetsClient:
    def __init__(self, credentials, sheet_id: str, headers: list[str] | None = None):
        self._client = gspread.authorize(credentials)
        self._spreadsheet = self._client.open_by_key(sheet_id)
        self.headers = list(headers or SHEET_HEADERS)
        self._worksheets: dict[str, Any] = {}
        self._key_cache: dict[str, set[str]] = {}

    # ------------------------------------------------------------------
    # 分頁
    # ------------------------------------------------------------------
    def worksheet(self, tab: str):
        if tab in self._worksheets:
            return self._worksheets[tab]

        try:
            worksheet = self._spreadsheet.worksheet(tab)
            self._warn_if_header_mismatch(tab, worksheet)
        except gspread.WorksheetNotFound:
            worksheet = self._spreadsheet.add_worksheet(
                title=tab, rows=1000, cols=len(self.headers)
            )
            self._init_new_sheet(worksheet)
            logger.info("已建立 Google Sheet 分頁：%s", tab)

        self._worksheets[tab] = worksheet
        return worksheet

    def _init_new_sheet(self, worksheet) -> None:
        worksheet.append_row(self.headers)

        last_col = self._column_letter(len(self.headers))
        worksheet.format(
            f"A1:{last_col}1",
            {"textFormat": {"bold": True}},
        )
        worksheet.freeze(rows=1)

        # 收費年月 / 計費期間維持文字，避免被 Google Sheets 轉成日期
        worksheet.format("B2:C1000", {"numberFormat": {"type": "TEXT"}})
        # 金額顯示千分位（第 5 欄 E: 應繳總金額）
        worksheet.format(
            "E2:E1000",
            {"numberFormat": {"type": "NUMBER", "pattern": "#,##0"}},
        )

    def _warn_if_header_mismatch(self, tab: str, worksheet) -> None:
        try:
            existing = worksheet.row_values(1)
        except Exception:
            return
        if not existing:
            logger.warning("分頁「%s」沒有標題列，將直接附加資料。", tab)
            return
        if existing[: len(self.headers)] != self.headers:
            logger.warning(
                "分頁「%s」的標題列與預期不同，仍會依既有欄位順序附加資料。",
                tab,
            )

    @staticmethod
    def _column_letter(index: int) -> str:
        letters = ""
        while index > 0:
            index, remainder = divmod(index - 1, 26)
            letters = chr(65 + remainder) + letters
        return letters or "A"

    # ------------------------------------------------------------------
    # 寫入
    # ------------------------------------------------------------------
    def append_record(
        self,
        tab: str,
        record: BillRecord,
        archive_name: str,
    ) -> str:
        """寫入一列，回傳 "appended" 或 "duplicate"，並保持 B 欄（收費年月）由遠到近排序。"""
        worksheet = self.worksheet(tab)
        keys = self._load_keys(tab, worksheet)

        key = self._make_key(record.bill_type, record.billing_period or record.period)
        if key and key in keys:
            return "duplicate"

        processed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row = record.sheet_row(archive_name, processed_at)
        # RAW：不讓 Sheets 將文字解讀為公式/日期（型別由 sheet_row 的 int/str 決定）；
        # 再對文字格做公式注入防護（前綴 ' 強制純文字）
        safe_row = [self._neutralize_formula(value) for value in row]
        worksheet.append_row(safe_row, value_input_option="RAW")

        # 自動依 B 欄（收費年月）從遠到近（升冪）排序
        try:
            worksheet.sort((2, "asc"))
        except Exception as e:
            logger.debug("分頁「%s」自動排序跳過或失敗: %s", tab, e)

        if key:
            keys.add(key)
        return "appended"

    @staticmethod
    def _neutralize_formula(value: Any) -> Any:
        """若文字以公式前綴開頭，加上前導單引號強制轉為純文字。"""
        if not isinstance(value, str):
            return value
        stripped = value.lstrip(" \t\r\n")
        if stripped[:1] in _FORMULA_PREFIXES:
            return "'" + value
        return value

    def is_duplicate(self, tab: str, record: BillRecord) -> bool:
        key = self._make_key(record.bill_type, record.billing_period or record.period)
        if not key:
            return False
        worksheet = self.worksheet(tab)
        return key in self._load_keys(tab, worksheet)

    def _load_keys(self, tab: str, worksheet) -> set[str]:
        if tab in self._key_cache:
            return self._key_cache[tab]

        rows = worksheet.get_all_values()
        keys: set[str] = set()
        for row in rows[1:]:  # 跳過標題列
            if len(row) < 3:
                continue
            # row[0]: 帳單類型, row[2]: 計費期間, row[1]: 收費年月
            period_val = row[2] if len(row) > 2 and row[2] else (row[1] if len(row) > 1 else "")
            key = self._make_key(row[0], period_val)
            if key:
                keys.add(key)

        self._key_cache[tab] = keys
        return keys

    @staticmethod
    def _make_key(bill_type: Any, period_info: Any) -> str | None:
        if not bill_type or not period_info:
            return None

        def normalize(value: Any) -> str:
            text = unicodedata.normalize("NFKC", str(value))
            text = re.sub(r"\s+", "", text)
            text = _DASH_VARIANTS.sub("-", text)
            return text.upper()

        return f"{normalize(bill_type)}|{normalize(period_info)}"

    def sort_by_period(self, tab: str) -> None:
        """依 B 欄（收費年月）由遠到近（升冪）排序。"""
        worksheet = self.worksheet(tab)
        worksheet.sort((2, "asc"))
