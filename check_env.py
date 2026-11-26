#!/usr/bin/env python
"""檢查 Python 版本與套件可用性。"""

from __future__ import annotations

import importlib.util
import platform
import sys
from importlib.metadata import PackageNotFoundError, version

CHECKS = (
    ("googleapiclient", "google-api-python-client"),
    ("google_auth_oauthlib", "google-auth-oauthlib"),
    ("gspread", "gspread"),
    ("dotenv", "python-dotenv"),
    ("keyring", "keyring"),
    ("pikepdf", "pikepdf"),
    ("pdfplumber", "pdfplumber"),
    ("pymupdf", "pymupdf"),
    ("paddleocr", "paddleocr"),
    ("paddle", "paddlepaddle"),
)


def _status(module_name: str) -> tuple[bool, str]:
    candidates = [module_name]
    if module_name == "pymupdf":
        candidates.append("fitz")  # 舊版 PyMuPDF

    if not any(importlib.util.find_spec(name) for name in candidates):
        return False, "未安裝"
    try:
        return True, version(
            {
                "googleapiclient": "google-api-python-client",
                "google_auth_oauthlib": "google-auth-oauthlib",
                "dotenv": "python-dotenv",
                "pymupdf": "pymupdf",
                "paddle": "paddlepaddle",
            }.get(module_name, module_name)
        )
    except PackageNotFoundError:
        return True, "已安裝（版本未知）"
    except Exception:
        return True, "已安裝（版本讀取失敗）"


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    print("=" * 60)
    print("Python 環境檢查")
    print("=" * 60)
    print(f"Python 版本 : {sys.version.split()[0]}")
    print(f"執行檔      : {sys.executable}")
    print(f"作業系統    : {platform.platform()}")
    print()

    major, minor = sys.version_info[:2]
    ok_python = (major, minor) in ((3, 11), (3, 12))
    print(
        f"版本建議    : {'OK（3.11 / 3.12）' if ok_python else '不建議'}"
    )
    if not ok_python:
        print(
            "  ⚠ paddlepaddle / pikepdf 可能沒有這個版本的預編譯 wheel。\n"
            "    建議安裝 Python 3.11 後用 .venv 執行本專案。"
        )
    print()

    missing = []
    print("套件狀態：")
    for module_name, package_name in CHECKS:
        installed, detail = _status(module_name)
        mark = "✓" if installed else "✗"
        print(f"  {mark} {package_name:<26} {detail}")
        if not installed:
            missing.append(package_name)

    print()

    from pathlib import Path

    root = Path(__file__).resolve().parent
    for name, path in (
        (".env", root / ".env"),
        ("credentials.json", root / "credentials.json"),
        ("config/properties.json", root / "config" / "properties.json"),
    ):
        print(f"  {'✓' if path.exists() else '✗'} {name}")

    print()
    print("密碼金鑰狀態：")
    try:
        import keyring
        keyring_pwd = keyring.get_password("bill_automation", "pdf_passwords")
        if keyring_pwd:
            print("  ✓ Windows Keyring   已設定 PDF 密碼（推薦，安全存放於 Windows 認證管理員）")
        else:
            print("  - Windows Keyring   尚未設定（可執行 python set_password.py 設定）")
    except Exception as exc:
        print(f"  ✗ Windows Keyring   讀取失敗：{exc}")

    print()
    if missing:
        print("缺少套件，請執行：")
        print(f"  python -m pip install {' '.join(missing)}")
        if "paddleocr" in missing or "paddlepaddle" in missing:
            print("  （PaddleOCR 僅用於掃描件備援，不安裝也能處理文字型 PDF）")
    else:
        print("所有套件皆已安裝。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
