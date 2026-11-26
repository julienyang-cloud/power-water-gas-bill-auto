#!/usr/bin/env python
"""將 PDF 密碼安全儲存於 Windows 認證管理員 (Keyring)。

使用方式：
    python set_password.py                    # 互動式逐組輸入或貼上
    python set_password.py "A123,B456"        # 直接帶入多組密碼
    python set_password.py --show            # 檢查目前是否已設定（遮罩顯示）
    python set_password.py --clear           # 刪除已儲存的密碼
"""

from __future__ import annotations

import argparse
import re
import sys

from core.config import (
    KEYRING_KEY,
    KEYRING_SERVICE,
    delete_keyring_passwords,
    get_keyring_passwords,
    set_keyring_passwords,
)
from core.logger import mask


def parse_passwords(text: str) -> list[str]:
    """支援半形逗號、全形逗號、分號、空格、換行分隔。"""
    if not text:
        return []
    parts = re.split(r"[,，;；\s\r\n]+", text.strip().strip('"').strip("'"))
    return [p.strip().strip('"').strip("'") for p in parts if p.strip()]


def interactive_collect() -> list[str]:
    print("======================================================")
    print("  設定 PDF 解密密碼至 Windows 認證管理員 (Keyring)")
    print("======================================================")
    print("說明：")
    print("  - 水電瓦斯帳單密碼通常是「身分證字號」（英文字母請大寫）或「統一編號」。")
    print("  - 你可以「逐組輸入」，也可以「用逗號分開一次貼上多組」。")
    print("------------------------------------------------------")

    collected: list[str] = []
    index = 1

    while True:
        prompt = (
            f"請輸入第 {index} 組密碼："
            if index == 1
            else f"請輸入第 {index} 組密碼（已完成請直接按 Enter）："
        )
        try:
            raw = input(prompt).strip()
        except (KeyboardInterrupt, EOFError):
            print("\n已取消設定。")
            return []

        if not raw:
            if collected:
                break
            else:
                print("未輸入任何密碼，取消設定。")
                return []

        # 自動偵測是否一次貼上多組（例如逗號或空格分隔）
        tokens = parse_passwords(raw)
        if len(tokens) > 1:
            print(f"  ✓ 偵測到 {len(tokens)} 組密碼：")
            for t in tokens:
                print(f"    - {mask(t, keep=2)}")
                collected.append(t)
            break
        elif len(tokens) == 1:
            pwd = tokens[0]
            collected.append(pwd)
            print(f"  ✓ 已加入第 {index} 組：{mask(pwd, keep=2)}")
            index += 1

    return collected


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="設定 PDF 解密密碼至 Windows 認證管理員")
    parser.add_argument("password", nargs="?", default=None, help="密碼（多組以逗號或空格分隔）")
    parser.add_argument("--show", action="store_true", help="查看目前設定狀態")
    parser.add_argument("--clear", action="store_true", help="清除目前儲存的密碼")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="覆寫全部密碼（預設為在原有密碼後新增，不會覆蓋）",
    )
    args = parser.parse_args(argv)

    if args.show:
        passwords = get_keyring_passwords()
        if passwords:
            print(f"Windows Keyring 目前已儲存 {len(passwords)} 組密碼：")
            for idx, pwd in enumerate(passwords, 1):
                print(f"  [{idx}] {mask(pwd, keep=2)}")
        else:
            print("Windows Keyring 目前未設定密碼。")
        return 0

    if args.clear:
        if delete_keyring_passwords():
            print("已自 Windows Keyring 清除 PDF 密碼。")
        else:
            print("未找到已設定的密碼或清除失敗。")
        return 0

    if args.password:
        passwords = parse_passwords(args.password)
    else:
        passwords = interactive_collect()

    if not passwords:
        return 1

    before = get_keyring_passwords()
    if set_keyring_passwords(passwords, append=not args.replace):
        saved = get_keyring_passwords()
        added = len(saved) - len(before)
        print()
        print("======================================================")
        print("✓ 成功儲存至 Windows 認證管理員 (Keyring)！")
        if args.replace:
            print(f"  模式：覆寫（已儲存 {len(saved)} 組）")
        else:
            print(f"  模式：新增（本次新增 {added} 組，合計 {len(saved)} 組）")
        for idx, pwd in enumerate(saved, 1):
            print(f"    密碼 {idx}：{mask(pwd, keep=2)}")
        print("======================================================")
        print("安全建議：密碼已安全存放在 Windows 系統保險箱中，")
        print("你可以放心地將 .env 中的 PDF_PASSWORDS 刪除或留空。")
        return 0
    else:
        print("✗ 儲存至 Windows Keyring 失敗，請確認目前使用者權限。")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
