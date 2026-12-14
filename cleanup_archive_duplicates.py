"""清理歸檔目錄中同一期的重複 PDF，只保留「通知單」。

安全預設為 dry-run（只預覽不異動），必須加 --apply 才會真的刪除/改名。
歸檔根目錄優先序：--base 參數 > 環境變數 OUTPUT_BASE_DIR > .env > C:\\Bills_Archive。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

import pdfplumber

from core.archiver import DOC_KIND_LABELS, DOC_KIND_NOTICE, detect_doc_kind

DUP_SUFFIX = re.compile(r"^(?P<stem>.+)_(?P<n>\d{1,3})$")


def _default_base() -> Path:
    env_value = (os.getenv("OUTPUT_BASE_DIR") or "").strip()
    if env_value:
        return Path(env_value).expanduser()

    env_file = Path(__file__).resolve().parent / ".env"
    try:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            match = re.match(r"\s*OUTPUT_BASE_DIR\s*=\s*(.+?)\s*$", line)
            if match:
                value = match.group(1).strip().strip('"').strip("'")
                if value:
                    return Path(value).expanduser()
    except OSError:
        pass
    return Path(r"C:\Bills_Archive")


def doc_kind(path: Path) -> str:
    try:
        with pdfplumber.open(path) as pdf:
            text = "\n".join((page.extract_text() or "") for page in pdf.pages[:2])
        return detect_doc_kind(text)
    except Exception as exc:  # 無法讀取時保守處理
        print(f"    [警告] 無法讀取 {path.name}: {exc}")
        return "unknown"


def is_locked(path: Path) -> bool:
    """以重新命名測試檔案是否被其他程式（如 Acrobat）佔用（會立即改回原名）。"""
    probe = path.with_name(path.name + ".__lockcheck")
    if probe.exists():
        return True
    try:
        path.rename(probe)
    except OSError:
        return True
    probe.rename(path)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="清理歸檔中的重複 PDF，只保留通知單")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="實際刪除/改名（未加此參數時僅預覽，不異動任何檔案）",
    )
    parser.add_argument("--base", default=None, help="歸檔根目錄（預設讀 OUTPUT_BASE_DIR / .env）")
    args = parser.parse_args(argv)

    apply = bool(args.apply)
    base = Path(args.base).expanduser() if args.base else _default_base()
    base_resolved = base.resolve()

    print(f"歸檔根目錄：{base}")
    print("模式：正式執行（--apply）" if apply else "模式：預覽（dry-run，不異動檔案；加 --apply 才執行）")

    removed = 0
    renamed = 0

    for folder in sorted(p for p in base.iterdir() if p.is_dir()):
        # containment：跳過 symlink 資料夾與跳脫根目錄的路徑
        if folder.is_symlink():
            print(f"\n=== {folder.name} ===（略過：symlink 資料夾）")
            continue
        if not folder.resolve().is_relative_to(base_resolved):
            print(f"\n=== {folder.name} ===（略過：路徑超出根目錄）")
            continue

        print(f"\n=== {folder.name} ===")
        groups: dict[str, list[Path]] = defaultdict(list)
        for pdf in sorted(folder.glob("*.pdf")):
            if pdf.is_symlink():
                print(f"  [略過 symlink] {pdf.name}")
                continue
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
                    if apply:
                        if target.exists():
                            target.unlink()
                            removed += 1
                        files[0].rename(target)
                        print(f"  [改名] {files[0].name} -> {target.name}")
                    else:
                        print(f"  [預覽改名] {files[0].name} -> {target.name}")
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
                if apply:
                    path.unlink()
                    print(f"    [刪除] {path.name}（{DOC_KIND_LABELS.get(kind, kind)}）")
                else:
                    print(f"    [預覽刪除] {path.name}（{DOC_KIND_LABELS.get(kind, kind)}）")
                removed += 1

            if chosen != target:
                if apply:
                    if target.exists():
                        target.unlink()
                        removed += 1
                    chosen.rename(target)
                    print(f"    [改名] {chosen.name} -> {target.name}")
                else:
                    print(f"    [預覽改名] {chosen.name} -> {target.name}")
                renamed += 1

    if apply:
        print(f"\n完成：刪除 {removed} 份、改名 {renamed} 份。")
    else:
        print(f"\n預覽完成：將刪除 {removed} 份、改名 {renamed} 份。未異動任何檔案；加 --apply 才執行。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
