"""新竹瓦斯帳單解析器。"""

from __future__ import annotations

import re

from .base import (
    BaseParser,
    BillRecord,
    norm_roc_date,
    roc_to_ad,
    to_int,
)


class GasParser(BaseParser):
    bill_type = "瓦斯費"
    detect_keywords = (
        "新竹瓦斯",
        "瓦斯",
        "用戶號碼",
        "預定扣繳日期",
        "收費月份",
        "實用度數",
    )
    address_labels = ("裝置地址", "使用地址", "通訊地址", "帳單地址", "地址")

    def parse(self, text: str) -> BillRecord | None:
        if not text:
            return None

        record = BillRecord(bill_type=self.bill_type)

        # 表格版型（例如：用戶號碼 電腦編號 繳費期限 應繳總金額）
        table_match = re.search(
            r"用戶號碼\s+電腦編號\s+繳費期限\s+應繳總金額\s*\n\s*(\d{7})\s+(\d{11,15})\s+(\d{2,3}/\d{1,2}/\d{1,2})\s+(\d+)",
            text,
        )

        record.user_id = (
            table_match.group(1) if table_match else self._extract_user_id(text)
        )

        period_raw = self.find_groups(
            r"收費月份\s*:?\s*(\d{3})\s*年\s*(\d{1,2})\s*月",
            text,
        )
        if period_raw:
            record.period = roc_to_ad(period_raw[0], period_raw[1])

        period_range = self.find_groups(r"(\d{7})\s*[-~]\s*(\d{7})", text)
        if period_range:
            record.billing_period = f"{period_range[0]}-{period_range[1]}"

        record.usage = to_int(
            self.search_any(
                (
                    r"實用度數\s*:?\s*([\d,]+)",
                    r"本期度數\s*:?\s*([\d,]+)",
                ),
                text,
            )
        )

        # 金額優先順序：
        # 1. 完整表格行末金額
        # 2. 單行「應 繳 總 金 額 234」
        # 3. 本期應繳金額
        amount_raw: str | None = None
        if table_match:
            amount_raw = table_match.group(4)

        if not amount_raw:
            for line in text.splitlines():
                line_clean = re.sub(r"[ \t]+", "", line)
                m = re.search(r"應繳總金額[:：]?\$?([\d,]+)", line_clean)
                if m and to_int(m.group(1)) != to_int(record.user_id):
                    amount_raw = m.group(1)
                    break

        if not amount_raw:
            amount_raw = self.search(r"本期應繳金額\s*:?\s*\$?\s*([\d,]+)\s*元?", text)

        record.amount = to_int(amount_raw)

        # 繳費期限 / 扣繳日期
        due_raw: str | None = None
        if table_match:
            due_raw = table_match.group(3)
        if not due_raw:
            due_raw = self._extract_due_date(text)
        record.due_date = norm_roc_date(due_raw)

        record.address = self.find_address(text)

        record.raw = {
            "user_id": record.user_id,
            "period_raw": period_raw,
            "billing_period": record.billing_period,
            "usage": record.usage,
            "amount": record.amount,
            "due_raw": due_raw,
        }
        return record

    # ------------------------------------------------------------------
    def _extract_user_id(self, text: str) -> str | None:
        # 優先抓「用戶號碼」同一行 / 緊接的 7 碼數字
        for pattern in (
            r"用戶號碼\s*:?\s*(\d{7})\b",
            r"電腦編號\s*:?\s*(\d{7})\b",
        ):
            value = self.search(pattern, text)
            if value and not self._looks_like_roc_date(value):
                return value

        index = text.find("用戶號碼")
        if index < 0:
            return None

        segment = text[index + len("用戶號碼"): index + len("用戶號碼") + 200]
        for match in re.finditer(r"\b(\d{7})\b", segment):
            candidate = match.group(1)
            if not self._looks_like_roc_date(candidate):
                return candidate
        return None

    def _extract_due_date(self, text: str) -> str | None:
        index = text.find("預定扣繳日期")
        if index >= 0:
            segment = text[index: index + 200]
            match = re.search(r"(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})", segment)
            if match:
                return match.group(1)

        return self.search_any(
            (
                r"扣繳日期\s*:?\s*(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
                r"繳費期限\s*:?\s*(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
            ),
            text,
        )

    @staticmethod
    def _looks_like_roc_date(value: str) -> bool:
        """避免把計費期間的 1150604 誤認成用戶號碼。"""
        if len(value) != 7 or not value.isdigit():
            return False
        year = int(value[:3])
        month = int(value[3:5])
        day = int(value[5:7])
        return 100 <= year <= 130 and 1 <= month <= 12 and 1 <= day <= 31
