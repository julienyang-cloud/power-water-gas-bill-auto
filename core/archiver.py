"""歸檔：依分類結果搬移 PDF 並重新命名。"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def safe_filename(name: str, max_length: int = 120) -> str:
    """移除 Windows 不允許的字元，並避開保留名稱。"""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name))
    cleaned = cleaned.strip(" .")
    cleaned = cleaned[:max_length].strip(" .")
    if not cleaned:
        return "untitled"
    if cleaned.upper() in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned


def build_archive_path(
    base_dir: Path,
    folder_name: str,
    period: str | None,
    bill_type: str,
) -> Path:
    folder = Path(base_dir) / safe_filename(folder_name)
    filename = f"{safe_filename(period or '未知年月')}_{safe_filename(bill_type)}.pdf"
    return folder / filename


def _unique_path(target: Path) -> Path:
    """檔名已存在時依序加上 _2、_3…"""
    if not target.exists():
        return target
    counter = 2
    while True:
        candidate = target.with_name(f"{target.stem}_{counter}{target.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def archive_pdf(
    source: Path,
    base_dir: Path,
    folder_name: str,
    period: str | None,
    bill_type: str,
) -> Path:
    """搬移 PDF 到 {base_dir}/{folder_name}/{period}_{bill_type}.pdf。"""
    source = Path(source)
    if not source.exists():
        raise FileNotFoundError(f"要歸檔的檔案不存在：{source}")

    target = build_archive_path(base_dir, folder_name, period, bill_type)
    target.parent.mkdir(parents=True, exist_ok=True)
    target = _unique_path(target)
    shutil.move(str(source), str(target))
    return target
