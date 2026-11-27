"""一次性清理歸檔目錄中同一期的重複 PDF，只保留「通知單」。"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from pathlib import Path

import pdfplumber

from core.archiver import DOC_KIND_LABELS, DOC_KIND_NOTICE, detect_doc_kind

BASE = Path(r"C:\Bills_Archive")
DUP_SUFFIX = re.compile(r"^(?P<stem>.+)_(?P<n>\d{1,3})$")


def doc_kind(path: Path) -> str:
    try:
        with pdfplumber.open(path) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages[:2])
        return detect_doc_kind(text)
    except Exception as exc:  # 無法讀取時保守處理
        print(f"    [警告] 無法讀取 {path.name}: {exc}")
        return "unknown"


def is_locked(path: Path) -> bool:
    """以重新命名測試檔案是否被其他程式（如 Acrobat）佔用。"""
    probe = path.with_name(path.name + ".__lockcheck")
    if probe.exists():
        return True
    try:
        path.rename(probe)
    except OSError:
        return True
    probe.rename(path)
    return False


def main() -> int:
    removed = 0
    renamed = 0

    for folder in sorted(p for p in BASE.iterdir() if p.is_dir()):
        print(f"\n=== {folder.name} ===")
        groups: dict[str, list[Path]] = defaultdict(list)
        for pdf in sorted(folder.glob("*.pdf")):
            match = DUP_SUFFIX.match(pdf.stem)
            key = match.group("stem") if match else pdf.stem
            groups[key].append(pdf)

        for key, files in sorted(groups.items()):
            target = folder / f"{key}.pdf"

            if len(files) == 1:
                if files[0] != target:
                    if is_locked(files[0]) or (target.exists() and is_locked(target)):
                        print(f"  {key}: 略過改名（檔案被佔用）")
                        continue
                    if target.exists():
                        target.unlink()
                    files[0].rename(target)
                    print(f"  [改名] {files[0].name} -> {target.name}")
                    renamed += 1
                continue

            locked = [path for path in files if is_locked(path)]
            if locked:
                print(f"  {key}: 略過（檔案被其他程式佔用：{', '.join(p.name for p in locked)}）")
                continue

            kinds = [(path, doc_kind(path)) for path in files]
            notices = [path for path, kind in kinds if kind == DOC_KIND_NOTICE]
            chosen = notices[0] if notices else kinds[0][0]
            chosen_kind = next(kind for path, kind in kinds if path == chosen)

            print(
                f"  {key}: {len(files)} 份 -> 保留 {chosen.name}"
                f"（{DOC_KIND_LABELS.get(chosen_kind, chosen_kind)}）"
            )
            for path, kind in kinds:
                if path == chosen:
                    continue
                path.unlink()
                removed += 1
                print(f"    [刪除] {path.name}（{DOC_KIND_LABELS.get(kind, kind)}）")

            if chosen != target:
                if target.exists():
                    target.unlink()
                    removed += 1
                chosen.rename(target)
                renamed += 1
                print(f"    [改名] {chosen.name} -> {target.name}")

    print(f"\n完成：刪除 {removed} 份、改名 {renamed} 份。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
