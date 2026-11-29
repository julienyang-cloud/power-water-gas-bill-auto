"""日誌、PII 遮罩與終端美化輸出。"""

from __future__ import annotations

import logging
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

LOGGER_NAME = "bills"


class ConsoleFormatter(logging.Formatter):
    """終端輸出格式器：INFO 等級保持純文字縮排；WARNING/ERROR 顯示明顯標籤。"""

    def format(self, record: logging.LogRecord) -> str:
        msg = record.getMessage()
        if record.levelno == logging.WARNING:
            return f"[⚠ 警告] {msg}"
        if record.levelno >= logging.ERROR:
            return f"[✗ 錯誤] {msg}"
        if record.levelno == logging.DEBUG:
            return f"[調試] {msg}"
        return msg


_LOG_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _sanitize_log_value(value: Any) -> Any:
    """移除日誌參數中的換行與控制字元，避免日誌注入（偽造日誌行）。"""
    if not isinstance(value, str):
        return value
    cleaned = _LOG_UNSAFE.sub("", value)
    return cleaned.replace("\r", "\\r").replace("\n", "\\n")


class LogInjectionFilter(logging.Filter):
    """只淨化 %s 參數，保留格式字串中刻意安排的換行。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, dict):
            record.args = {
                key: _sanitize_log_value(val) for key, val in record.args.items()
            }
        elif record.args:
            record.args = tuple(_sanitize_log_value(val) for val in record.args)
        return True


def setup_logger(log_dir: Path, verbose: bool = True) -> logging.Logger:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(LOGGER_NAME)
    if not any(isinstance(f, LogInjectionFilter) for f in logger.filters):
        logger.addFilter(LogInjectionFilter())
    if logger.handlers:
        return logger

    logger.setLevel(logging.DEBUG)

    # 1. 終端輸出：簡潔、無雜訊、美化格式
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO if verbose else logging.WARNING)
    console.setFormatter(ConsoleFormatter())
    logger.addHandler(console)

    # 2. 檔案日誌：包含精確時間戳記與層級，方便追查排程或歷史紀錄
    file_formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    log_file = log_dir / f"run_{datetime.now():%Y%m%d}.log"
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)

    logger.propagate = False
    return logger


def mask(value: str | None, keep: int = 4) -> str:
    """日誌用遮罩：只保留前幾碼，避免寫入完整帳號 / 地址。"""
    if not value:
        return "(空)"
    text = str(value)
    if len(text) <= keep:
        return text[:1] + "***"
    return text[:keep] + "***"


def str_width(text: Any) -> int:
    """計算包含全形/中文字的終端顯示寬度。"""
    s = str(text if text is not None else "")
    width = 0
    for ch in s:
        status = unicodedata.east_asian_width(ch)
        width += 2 if status in ("W", "F") else 1
    return width


def pad_to_width(text: Any, target_width: int, align: str = "left") -> str:
    """依照終端顯示寬度進行對齊補空白。"""
    s = str(text if text is not None else "")
    cur_width = str_width(s)
    pad = max(0, target_width - cur_width)
    if align == "right":
        return " " * pad + s
    if align == "center":
        left = pad // 2
        right = pad - left
        return " " * left + s + " " * right
    return s + " " * pad


def render_table(headers: list[str], rows: list[list[Any]]) -> str:
    """繪製相容 Windows 終端與中文字寬度的表格。"""
    if not headers:
        return ""

    num_cols = len(headers)
    widths = [str_width(h) for h in headers]

    for row in rows:
        for idx in range(min(num_cols, len(row))):
            widths[idx] = max(widths[idx], str_width(row[idx]))

    # 兩側預留 1 空白
    col_widths = [w + 2 for w in widths]

    border = "+" + "+".join("-" * w for w in col_widths) + "+"

    header_cells = [
        " " + pad_to_width(h, w - 2, align="center") + " "
        for h, w in zip(headers, col_widths)
    ]
    header_line = "|" + "|".join(header_cells) + "|"

    data_lines: list[str] = []
    for row in rows:
        cells = []
        for idx in range(num_cols):
            val = row[idx] if idx < len(row) else ""
            align = "right" if isinstance(val, (int, float)) or (str(val).startswith("$")) else "left"
            cells.append(" " + pad_to_width(val, col_widths[idx] - 2, align=align) + " ")
        data_lines.append("|" + "|".join(cells) + "|")

    output = [border, header_line, border]
    output.extend(data_lines)
    output.append(border)
    return "\n".join(output)
