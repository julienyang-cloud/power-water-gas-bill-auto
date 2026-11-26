"""帳單解析器派發。"""

from __future__ import annotations

from .base import BillRecord, BaseParser, normalize_text, roc_to_ad
from .gas_parser import GasParser
from .power_parser import PowerParser
from .water_parser import WaterParser

PARSERS: tuple[BaseParser, ...] = (WaterParser(), PowerParser(), GasParser())

# 判斷解析品質時參考的欄位
_SCORED_FIELDS = ("period", "user_id", "amount", "billing_period", "due_date", "usage", "address")

__all__ = [
    "BillRecord",
    "PARSERS",
    "detect_bill_type",
    "normalize_text",
    "parse_bill",
    "roc_to_ad",
]


def detect_bill_type(text: str) -> str | None:
    """用關鍵字分數判斷帳單類型（水費 / 電費 / 瓦斯費）。"""
    if not text:
        return None
    scored = sorted(
        ((parser.score(text), parser.bill_type) for parser in PARSERS),
        reverse=True,
    )
    if not scored or scored[0][0] <= 0:
        return None
    return scored[0][1]


def parse_bill(text: str) -> BillRecord | None:
    """偵測類型並解析；偵測不到時嘗試所有解析器，取欄位最完整者。"""
    if not text:
        return None

    scored = sorted(
        ((parser.score(text), index, parser) for index, parser in enumerate(PARSERS)),
        key=lambda item: (-item[0], item[1]),
    )
    candidates = [parser for score, _, parser in scored if score > 0]
    if not candidates:
        candidates = [parser for _, _, parser in scored]

    best: BillRecord | None = None
    best_fill = -1

    for parser in candidates:
        try:
            record = parser.parse(text)
        except Exception:
            continue
        if record is None:
            continue
        fill = sum(1 for name in _SCORED_FIELDS if getattr(record, name, None) not in (None, ""))
        if fill > best_fill:
            best, best_fill = record, fill
        # 已經有足夠欄位就不必再試其他解析器
        if best_fill >= 4:
            break

    return best
