"""依水號 / 電號 / 瓦斯號或地址關鍵字，把帳單分類到對應物件。"""

from __future__ import annotations

import re
import unicodedata

from .config import UNCLASSIFIED_NAME

_DASHES = "‐‑‒–—―−－"

_CN_DIGITS = {
    "零": "0",
    "〇": "0",
    "一": "1",
    "二": "2",
    "兩": "2",
    "三": "3",
    "四": "4",
    "五": "5",
    "六": "6",
    "七": "7",
    "八": "8",
    "九": "9",
}

_FLOOR_PATTERN = re.compile(r"([0-9零〇一二兩三四五六七八九十]+)\s*(?:樓|[Ff])")


def _cn_to_number(token: str) -> str:
    """把「五」「十」「十一」轉成「5」「10」「11」；阿拉伯數字原樣返回。"""
    if token.isdigit():
        return token
    if "十" in token:
        left, _, right = token.partition("十")
        tens = int(_CN_DIGITS.get(left, "1")) if left else 1
        ones = int(_CN_DIGITS.get(right, "0")) if right else 0
        return str(tens * 10 + ones)
    converted = "".join(_CN_DIGITS.get(ch, ch) for ch in token)
    return converted or token


def _normalize_floor(text: str) -> str:
    """5樓 / 五樓 / 5f → 5F。"""
    return _FLOOR_PATTERN.sub(lambda m: _cn_to_number(m.group(1)) + "F", text)


def _base_normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("臺", "台")
    for ch in _DASHES:
        text = text.replace(ch, "-")
    return text


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", _base_normalize(text))


def text_variants(text: str) -> set[str]:
    """產生用於比對的文字變體（去空白、樓層正規化、去連字號）。"""
    compact = _compact(text)
    floor = _normalize_floor(compact)
    variants = {
        compact,
        compact.replace("-", ""),
        floor,
        floor.replace("-", ""),
    }
    return {variant for variant in variants if variant}


def keyword_variants(keyword: str) -> set[str]:
    """產生關鍵字變體，兼容 5樓 / 五樓 / 5F 與全半形。"""
    base = _base_normalize(keyword)
    variants: set[str] = set()
    for item in (base, base.replace(" ", "")):
        floor = _normalize_floor(item)
        variants.update(
            {
                item,
                item.replace("-", ""),
                floor,
                floor.replace("-", ""),
            }
        )
    return {variant for variant in variants if variant}


class PropertyClassifier:
    def __init__(self, properties: list[dict]):
        self.properties = list(properties or [])

    def classify(self, text: str) -> dict:
        """回傳命中的物件設定；全部未命中時回傳「未分類_待確認」。"""
        if not text or not self.properties:
            return self._unclassified([])

        variants = text_variants(text)
        best_property: dict | None = None
        best_matched: list[str] = []
        best_score = 0

        for prop in self.properties:
            matched: list[str] = []
            for keyword in prop.get("keywords", []):
                if not keyword:
                    continue
                if any(
                    candidate in variant
                    for candidate in keyword_variants(str(keyword))
                    for variant in variants
                ):
                    matched.append(str(keyword))

            if not matched:
                continue

            # 命中越長、越具體的關鍵字分數越高
            score = sum(len(keyword) for keyword in matched)
            if score > best_score:
                best_property = prop
                best_matched = matched
                best_score = score

        if best_property is None:
            return self._unclassified([])

        result = dict(best_property)
        result["matched_keywords"] = best_matched
        return result

    @staticmethod
    def _unclassified(matched: list[str]) -> dict:
        return {
            "property_name": UNCLASSIFIED_NAME,
            "folder_name": UNCLASSIFIED_NAME,
            "sheet_tab": UNCLASSIFIED_NAME,
            "keywords": [],
            "matched_keywords": matched,
        }
