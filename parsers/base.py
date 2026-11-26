"""解析器共用工具與帳單資料模型。"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

# 各種破折號 / 連字號，統一轉成 ASCII "-"
_DASHES = "‐‑‒–—―−－"
# 全形空白
_IDEOGRAPHIC_SPACE = "\u3000"


def normalize_text(text: str) -> str:
    """NFKC 正規化、統一換行/空白、收斂空行。"""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace(_IDEOGRAPHIC_SPACE, " ")
    for ch in _DASHES:
        text = text.replace(ch, "-")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def roc_to_ad(year: Any, month: Any = None, day: Any = None) -> str | None:
    """民國年轉西元年字串。

    roc_to_ad(115) -> "2026"
    roc_to_ad(115, 10) -> "2026-10"
    roc_to_ad("115", "10", "5") -> "2026-10-05"
    """
    try:
        y = int(str(year).strip())
    except (TypeError, ValueError):
        return None
    if not 1 <= y <= 200:
        return None
    ad = y + 1911
    if not 1900 <= ad <= 2100:
        return None

    parts = [f"{ad:04d}"]
    if month is not None:
        try:
            m = int(str(month).strip())
        except (TypeError, ValueError):
            return None
        if not 1 <= m <= 12:
            return None
        parts.append(f"{m:02d}")
        if day is not None:
            try:
                d = int(str(day).strip())
            except (TypeError, ValueError):
                return None
            if not 1 <= d <= 31:
                return None
            parts.append(f"{d:02d}")
    return "-".join(parts)


def norm_roc_date(raw: str | None) -> str | None:
    """把 "115/10/05" 這類民國日期轉成 "2026-10-05"。"""
    if not raw:
        return None
    match = re.search(r"(\d{2,3})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})", raw)
    if not match:
        return None
    return roc_to_ad(match.group(1), match.group(2), match.group(3))


def to_int(value: Any) -> int | None:
    """去除千分位逗號與非數字後轉整數。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    digits = re.sub(r"[^\d]", "", str(value))
    return int(digits) if digits else None


@dataclass
class BillRecord:
    """單張帳單的解析結果。"""

    bill_type: str
    period: str | None = None          # 收費年月 YYYY-MM
    billing_period: str | None = None  # 計費期間原始字串（西元化前）
    user_id: str | None = None         # 水號 / 電號 / 瓦斯用戶號碼
    address: str | None = None         # 帳單地址
    usage: int | None = None           # 實用度數
    amount: int | None = None          # 應繳總金額
    due_date: str | None = None        # 預定扣繳日 YYYY-MM-DD
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_raw: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "bill_type": self.bill_type,
            "period": self.period,
            "billing_period": self.billing_period,
            "user_id": self.user_id,
            "address": self.address,
            "usage": self.usage,
            "amount": self.amount,
            "due_date": self.due_date,
        }
        if include_raw:
            data["raw"] = self.raw
        return data

    def sheet_row(self, archive_name: str, processed_at: str) -> list[Any]:
        """依 SHEET_HEADERS 順序產生一列（8 欄：不含用戶編號與帳單地址）。"""
        return [
            self.bill_type or "",
            self.period or "",
            self.billing_period or "",
            self.usage if self.usage is not None else "",
            self.amount if self.amount is not None else "",
            self.due_date or "",
            archive_name or "",
            processed_at or "",
        ]


class BaseParser:
    """三家解析器的共同父類。"""

    bill_type: str = ""
    detect_keywords: tuple[str, ...] = ()
    address_labels: tuple[str, ...] = ("帳單地址", "地址")

    # ---------- 偵測 ----------
    def score(self, text: str) -> int:
        """用關鍵字出現次數當作帳單類型分數。"""
        if not text:
            return 0
        return sum(text.count(keyword) for keyword in self.detect_keywords if keyword)

    # ---------- 擷取輔助 ----------
    def search(self, pattern: str, text: str, group: int = 1, flags: int = 0) -> str | None:
        match = re.search(pattern, text, flags)
        if not match:
            return None
        value = match.group(group)
        value = value.strip() if isinstance(value, str) else value
        return value or None

    def search_any(self, patterns: tuple[str, ...] | list[str], text: str, group: int = 1) -> str | None:
        for pattern in patterns:
            value = self.search(pattern, text, group)
            if value:
                return value
        return None

    def find_groups(self, pattern: str, text: str) -> tuple[str, ...] | None:
        match = re.search(pattern, text)
        return match.groups() if match else None

    def find_number_after(
        self,
        text: str,
        label: str,
        window: int = 80,
        pattern: str = r"\d{1,3}(?:,\d{3})+|\d+",
    ) -> str | None:
        """標籤後方的第一個數字，用於表格排版與主 regex 失配時的備援。"""
        index = text.find(label)
        if index < 0:
            return None
        segment = text[index + len(label): index + len(label) + window]
        match = re.search(pattern, segment)
        return match.group(0) if match else None

    def find_address(self, text: str) -> str | None:
        for label in self.address_labels:
            match = re.search(rf"{re.escape(label)}\s*:?\s*(.*)", text)
            if not match:
                continue
            value = (match.group(1) or "").strip()
            if not value:
                tail = text[match.end():].lstrip("\n ")
                value = tail.split("\n", 1)[0].strip()
            value = re.sub(r"\s{2,}", " ", value).strip(" :,，：")
            if value:
                return value[:100]
        return None

    # ---------- 解析 ----------
    def parse(self, text: str) -> BillRecord | None:  # pragma: no cover - 介面方法
        raise NotImplementedError
