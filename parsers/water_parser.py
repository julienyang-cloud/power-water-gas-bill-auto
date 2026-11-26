"""台灣自來水公司帳單解析器。"""

from __future__ import annotations

import re

from .base import (
    BaseParser,
    BillRecord,
    norm_roc_date,
    roc_to_ad,
    to_int,
)


class WaterParser(BaseParser):
    bill_type = "水費"
    detect_keywords = (
        "台灣自來水",
        "自來水公司",
        "水號",
        "用水地址",
        "本期實用度數",
        "收費年月",
    )
    address_labels = ("用水地址", "帳單地址", "地址")

    _USER_ID_PATTERNS = (
        r"水號\s*:?\s*(\d{2,3}\s*-\s*\d{6,10}\s*-\s*\d{1,2})",
        r"(\d{2,3}\s*-\s*\d{6,10}\s*-\s*\d{1,2})",
    )

    def parse(self, text: str) -> BillRecord | None:
        if not text:
            return None

        record = BillRecord(bill_type=self.bill_type)
        record.user_id = self._extract_user_id(text)

        period_raw = self.find_groups(
            r"(?:收費年月|繳費年月)\s*[:：]?\s*(\d{3})\s*/\s*(\d{1,2})",
            text,
        )
        if not period_raw:
            period_raw = self.find_groups(
                r"(\d{3})\s*年\s*(\d{1,2})\s*月(?:轉帳代繳|\(代收\)|水費)?",
                text,
            )
        if period_raw:
            record.period = roc_to_ad(period_raw[0], period_raw[1])

        record.billing_period = self._extract_billing_period(text)

        record.usage = to_int(
            self.search_any(
                (
                    r"本期實用度數\s*:?\s*([\d,]+)",
                    r"實用度數\s*:?\s*([\d,]+)",
                    r"用水度數\s*:?\s*([\d,]+)",
                ),
                text,
            )
        )

        amount_raw = self.search_any(
            (
                r"代繳(?:\(代收\))?[\s\n]*總金額\s*[:：]?\s*([\d,]+)\s*元?",
                r"應繳總金額\s*[:：]?\s*\$?\s*([\d,]+)\s*元?",
                r"應繳金額\s*[:：]?\s*\$?\s*([\d,]+)\s*元?",
                r"實收金額\s*[:：]?\s*\$?\s*([\d,]+)\s*元?",
            ),
            text,
        )
        if not amount_raw:
            amount_raw = self.find_number_after(text, "應繳總金額")
        if not amount_raw:
            amount_raw = self.find_number_after(text, "總金額")
        record.amount = to_int(amount_raw)

        due_raw = self.search_any(
            (
                r"(?:本期水費)?扣繳日(?:期)?\s*[:：]?\s*(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
                r"預定扣繳日期\s*[:：]?\s*(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
                r"繳費期限\s*[:：]?\s*(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
            ),
            text,
        )
        record.due_date = norm_roc_date(due_raw)

        record.address = self.find_address(text)

        # 收費年月抓不到時，用計費期間的起始年月推算
        if not record.period and record.billing_period:
            match = re.match(r"(\d{3})/(\d{1,2})", record.billing_period)
            if match:
                record.period = roc_to_ad(match.group(1), match.group(2))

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
        for pattern in self._USER_ID_PATTERNS:
            value = self.search(pattern, text)
            if value:
                return re.sub(r"\s*-\s*", "-", value)

        # 表格版型：站所 / 編號 / 檢號 三欄
        index = text.find("站所")
        if index >= 0:
            segment = text[index: index + 300]
            match = re.search(
                r"(\d{2,3})\D{0,10}?(\d{6,10})\D{0,10}?(\d{1,2})",
                segment,
            )
            if match:
                return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
        return None

    def _extract_billing_period(self, text: str) -> str | None:
        match = re.search(
            r"(\d{2,3})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})"
            r"\s*(?:至|[-~])\s*"
            r"(\d{2,3})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})",
            text,
        )
        if not match:
            return None
        start_y, start_m, start_d, end_y, end_m, end_d = match.groups()
        return (
            f"{int(start_y)}/{int(start_m):02d}/{int(start_d):02d}"
            f"-{int(end_y)}/{int(end_m):02d}/{int(end_d):02d}"
        )
