"""Gmail：搜尋帳單信件、下載 PDF 附件、加上「已處理」標籤。"""

from __future__ import annotations

import base64
import binascii
import logging
from pathlib import Path

from googleapiclient.discovery import build

from core.archiver import safe_filename

logger = logging.getLogger("bills")


class GmailClient:
    def __init__(
        self,
        credentials,
        label_name: str,
        *,
        max_attachment_bytes: int = 25 * 1024 * 1024,
        max_attachments_per_message: int = 10,
    ):
        self.service = build(
            "gmail", "v1", credentials=credentials, cache_discovery=False
        )
        self.label_name = label_name
        self.max_attachment_bytes = max(1, int(max_attachment_bytes))
        self.max_attachments_per_message = max(1, int(max_attachments_per_message))
        self._label_id: str | None = None

    # ------------------------------------------------------------------
    # 標籤
    # ------------------------------------------------------------------
    def ensure_label(self) -> str:
        """確保「已處理_已歸檔」標籤存在，回傳 label id。"""
        if self._label_id:
            return self._label_id

        response = self.service.users().labels().list(userId="me").execute()
        for label in response.get("labels", []):
            if label.get("name") == self.label_name:
                self._label_id = label["id"]
                return self._label_id

        body = {
            "name": self.label_name,
            "labelListVisibility": "labelShow",
            "messageListVisibility": "show",
        }
        created = (
            self.service.users().labels().create(userId="me", body=body).execute()
        )
        self._label_id = created["id"]
        logger.info("已建立 Gmail 標籤：%s", self.label_name)
        return self._label_id

    # ------------------------------------------------------------------
    # 搜尋與下載
    # ------------------------------------------------------------------
    def search_message_ids(self, query: str, max_results: int | None = None) -> list[str]:
        message_ids: list[str] = []
        page_token: str | None = None
        page_size = 100

        while True:
            if max_results is not None:
                remaining = max_results - len(message_ids)
                if remaining <= 0:
                    break
                limit = min(page_size, remaining)
            else:
                limit = page_size

            response = (
                self.service.users()
                .messages()
                .list(
                    userId="me",
                    q=query,
                    maxResults=limit,
                    pageToken=page_token,
                )
                .execute()
            )

            for message in response.get("messages", []):
                message_ids.append(message["id"])

            page_token = response.get("nextPageToken")
            if not page_token:
                break

        return message_ids

    @staticmethod
    def _iter_parts(payload: dict):
        yield payload
        for part in payload.get("parts", []) or []:
            yield from GmailClient._iter_parts(part)

    def download_pdf_attachments(self, message_id: str, dest_dir: Path) -> list[Path]:
        """下載該信件所有 PDF 附件，回傳本機路徑。"""
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)

        message = (
            self.service.users()
            .messages()
            .get(userId="me", id=message_id, format="full")
            .execute()
        )

        paths: list[Path] = []
        seen: set[str] = set()

        for index, part in enumerate(self._iter_parts(message.get("payload", {}))):
            filename = part.get("filename") or ""
            body = part.get("body") or {}
            attachment_id = body.get("attachmentId")

            if not filename.lower().endswith(".pdf"):
                continue

            if len(paths) >= self.max_attachments_per_message:
                logger.warning(
                    "附件數量超過上限（%d），略過其餘附件：%s",
                    self.max_attachments_per_message,
                    filename,
                )
                break

            if attachment_id:
                # 大型附件：內容需另外呼叫 attachments().get() 取得
                dedupe_key = attachment_id
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
                attachment = (
                    self.service.users()
                    .messages()
                    .attachments()
                    .get(userId="me", messageId=message_id, id=attachment_id)
                    .execute()
                )
                try:
                    raw = base64.urlsafe_b64decode(attachment.get("data", ""))
                except (binascii.Error, ValueError) as exc:
                    logger.warning("附件「%s」Base64 解碼失敗，略過：%s", filename, exc)
                    continue
            else:
                # 小型附件：內容直接內嵌在 body.data（沒有 attachmentId）
                data = body.get("data")
                if not data:
                    continue
                dedupe_key = f"{filename}:{body.get('size')}"
                if dedupe_key in seen:
                    continue
                seen.add(dedupe_key)
                try:
                    raw = base64.urlsafe_b64decode(data)
                except (binascii.Error, ValueError) as exc:
                    logger.warning("附件「%s」Base64 解碼失敗，略過：%s", filename, exc)
                    continue

            if not raw:
                logger.warning("附件「%s」解碼後為空，略過。", filename)
                continue

            # 資源與格式驗證：大小上限 + PDF 魔術字（檔名不可信）
            if len(raw) > self.max_attachment_bytes:
                logger.warning(
                    "附件「%s」大小 %d bytes 超過上限 %d，略過。",
                    filename,
                    len(raw),
                    self.max_attachment_bytes,
                )
                continue
            if not raw.startswith(b"%PDF-"):
                logger.warning("附件「%s」內容並非 PDF（缺少 %%PDF- 標頭），略過。", filename)
                continue

            target = dest_dir / f"{message_id}_{index}_{safe_filename(filename)}"
            target.write_bytes(raw)
            paths.append(target)

        return paths

    # ------------------------------------------------------------------
    # 標記完成（只加標籤，不移出收件匣）
    # ------------------------------------------------------------------
    def mark_processed(self, message_id: str) -> None:
        label_id = self.ensure_label()
        self.service.users().messages().modify(
            userId="me",
            id=message_id,
            body={"addLabelIds": [label_id]},
        ).execute()
