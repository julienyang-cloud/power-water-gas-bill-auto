"""台灣電力公司帳單解析器。"""

from __future__ import annotations

import re

from .base import (
    BaseParser,
    BillRecord,
    norm_roc_date,
    roc_to_ad,
    to_int,
)


class PowerParser(BaseParser):
    bill_type = "電費"
    detect_keywords = (
        "台灣電力",
        "台電",
        "電號",
        "用電地址",
        "經常度數",
        "繳費總金額",
    )
    address_labels = ("用電地址", "帳單地址", "地址")

    def parse(self, text: str) -> BillRecord | None:
        if not text:
            return None

        record = BillRecord(bill_type=self.bill_type)

        user_id = self.search(r"(\d{2}\s*-\s*\d{2}\s*-\s*\d{4}\s*-\s*\d{2}\s*-\s*\d)", text)
        if user_id:
            record.user_id = re.sub(r"\s*-\s*", "-", user_id)

        record.billing_period = self._extract_billing_period(text)
        record.period = self._extract_period(text, record.billing_period)

        record.usage = to_int(
            self.search_any(
                (
                    r"經常度數\s*:?\s*([\d,]+)",
                    r"本期度數\s*:?\s*([\d,]+)",
                ),
                text,
            )
        )

        amount_raw = self.search_any(
            (
                r"繳費總金額\s*:?\s*[*\s]*([\d,]+)\s*元",
                r"繳費總金額\s*:?\s*[*\s]*([\d,]+)",
                r"應繳總金額\s*:?\s*\$?\s*([\d,]+)\s*元?",
            ),
            text,
        )
        if not amount_raw:
            amount_raw = self.find_number_after(text, "繳費總金額")
        record.amount = to_int(amount_raw)

        due_raw = self.search_any(
            (
                r"繳費日期[^\d]{0,30}(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
                r"本次抄表日\s*/\s*扣款日\s*:?\s*"
                r"\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2}\s*[;,]\s*"
                r"(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
                r"扣款日\s*:?\s*(\d{2,3}\s*/\s*\d{1,2}\s*/\s*\d{1,2})",
            ),
            text,
        )
        record.due_date = norm_roc_date(due_raw)

        record.address = self.find_address(text)

        record.raw = {
            "user_id": record.user_id,
            "billing_period": record.billing_period,
            "usage": record.usage,
            "amount": record.amount,
            "due_raw": due_raw,
        }
        return record

    # ------------------------------------------------------------------
    def _extract_period(self, text: str, billing_period: str | None) -> str | None:
        # 標題通常在文件前段，先縮小範圍避免誤抓計費期間的日期
        for scope in (text[:800], text):
            match = re.search(r"(\d{3})\s*年\s*(\d{1,2})\s*月", scope)
            if match:
                return roc_to_ad(match.group(1), match.group(2))

        # 備援：用計費期間的結束年月
        if billing_period:
            match = re.search(r"-(\d{3})/(\d{1,2})/\d{1,2}$", billing_period)
            if match:
                return roc_to_ad(match.group(1), match.group(2))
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
