"""Google OAuth（Gmail + Sheets 共用同一份 token）。"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path

from core.config import SCOPES, Settings

logger = logging.getLogger("bills")


def _restrict_file_permissions(path) -> None:
    """將憑證檔限制為僅目前使用者可讀寫。

    Windows 使用 icacls 移除繼承並只授權目前使用者；POSIX 使用 chmod 600。
    """
    path = Path(path)
    if not path.exists():
        return

    if os.name == "nt":
        user = os.environ.get("USERNAME")
        if not user:
            return
        domain = os.environ.get("USERDOMAIN")
        principal = f"{domain}\\{user}" if domain else user
        try:
            result = subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:F"],
                check=False,
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                logger.warning("無法限縮 %s 的檔案權限（icacls exit %d）", path.name, result.returncode)
        except OSError as exc:
            logger.warning("無法限縮 %s 的檔案權限：%s", path.name, exc)
    else:
        try:
            os.chmod(path, 0o600)
        except OSError as exc:
            logger.warning("無法限縮 %s 的檔案權限：%s", path.name, exc)


def _stored_scopes(token_file) -> set[str]:
    """讀取 token.json 內實際授權的 scopes。"""
    try:
        data = json.loads(token_file.read_text(encoding="utf-8"))
    except Exception:
        return set()
    return set(data.get("scopes") or [])


def _has_required_scopes(credentials) -> bool:
    granted = set(getattr(credentials, "scopes", None) or [])
    if not granted:
        # 舊版 token 可能沒有記錄 scopes，先放行
        return True
    return set(SCOPES).issubset(granted)


def get_credentials(settings: Settings):
    """取得可用的 Google 憑證；必要時開啟瀏覽器授權並寫回 token.json。"""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    # credentials.json 含 client secret，先限縮為僅目前使用者可讀
    _restrict_file_permissions(settings.credentials_file)

    credentials = None
    stored_scopes = _stored_scopes(settings.token_file) if settings.token_file.exists() else set()

    if stored_scopes and not set(SCOPES).issubset(stored_scopes):
        logger.info("token.json 的授權範圍不足（需要 Gmail + Sheets），將重新授權。")
    elif settings.token_file.exists():
        try:
            credentials = Credentials.from_authorized_user_file(
                str(settings.token_file), SCOPES
            )
        except Exception as exc:
            logger.warning("讀取 token.json 失敗，將重新授權：%s", exc)
            credentials = None

    if credentials:
        if credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
            except Exception as exc:
                logger.warning("token 更新失敗，將重新授權：%s", exc)
                credentials = None
        elif not credentials.valid:
            credentials = None

    if credentials and credentials.valid and _has_required_scopes(credentials):
        return credentials

    if not settings.credentials_file.exists():
        raise FileNotFoundError(
            f"找不到 Google OAuth 憑證：{settings.credentials_file}\n"
            "請到 Google Cloud Console 建立「桌面應用程式」OAuth 用戶端，"
            "下載 JSON 後改名為 credentials.json 放在專案根目錄。"
        )

    logger.info("需要 Google 授權，請在瀏覽器完成登入…")
    flow = InstalledAppFlow.from_client_secrets_file(
        str(settings.credentials_file), SCOPES
    )
    credentials = flow.run_local_server(port=0, open_browser=True)

    settings.token_file.write_text(credentials.to_json(), encoding="utf-8")
    _restrict_file_permissions(settings.token_file)
    logger.info("授權完成，token 已儲存：%s", settings.token_file)
    return credentials
