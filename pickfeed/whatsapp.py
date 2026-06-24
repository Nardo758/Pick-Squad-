"""WhatsApp Cloud API client.

Three things this does:
  - send_text:        plain text message
  - send_interactive: text + up to 3 reply buttons
  - verify_signature: confirm incoming webhooks are from Meta
"""
import hashlib
import hmac
import logging
from typing import Optional

import aiofiles
import httpx

from .config import get_settings

logger = logging.getLogger(__name__)


class WhatsAppClient:
    def __init__(self) -> None:
        settings = get_settings()
        self.phone_number_id = settings.whatsapp_phone_number_id
        self.access_token = settings.whatsapp_access_token
        self.base_url = (
            f"https://graph.facebook.com/v21.0/{self.phone_number_id}"
        )

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    async def send_text(self, to: str, body: str) -> dict:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                f"{self.base_url}/messages",
                headers=self._headers(),
                json={
                    "messaging_product": "whatsapp",
                    "to": to,
                    "type": "text",
                    "text": {"body": body, "preview_url": True},
                },
            )
            r.raise_for_status()
            return r.json()

    async def send_interactive(
        self, to: str, body_text: str, buttons: list[dict]
    ) -> dict:
        """Send a message with up to 3 reply buttons.

        Each button dict: {"id": "btn_id", "title": "Label up to 20 chars"}
        """
        formatted = [
            {"type": "reply", "reply": {"id": b["id"], "title": b["title"][:20]}}
            for b in buttons[:3]
        ]
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                f"{self.base_url}/messages",
                headers=self._headers(),
                json={
                    "messaging_product": "whatsapp",
                    "to": to,
                    "type": "interactive",
                    "interactive": {
                        "type": "button",
                        "body": {"text": body_text},
                        "action": {"buttons": formatted},
                    },
                },
            )
            r.raise_for_status()
            return r.json()

    async def send_pick_card(self, to: str, pick: dict, handle: str) -> dict:
        """Send a pick as a text message with rich formatting.

        Phase 1 uses plain text for portability. Phase 2 swaps to interactive
        buttons (View tweet / Mute account / etc.).
        """
        arrow = "↑" if pick["direction"] == "long" else "↓"
        body = (
            f"${pick['ticker']}  {arrow} {pick['direction'].title()}  ·  "
            f"{pick['conviction'].title()} conviction\n"
            f"@{handle} — {pick['rationale']}\n\n"
            f"Reply ${pick['ticker']} to drill in, or /pause @{handle} to mute."
        )
        return await self.send_text(to, body)

    async def send_image(self, to: str, image_path: str, caption: str = "") -> dict:
        """Send an image message via WhatsApp Cloud API.

        Uploads the image to Meta's media servers first, then sends by media ID.
        This is the most reliable method for local files (no public URL needed).
        """
        # Step 1: Upload media to WhatsApp
        upload_url = f"https://graph.facebook.com/v21.0/{self.phone_number_id}/media"
        async with aiofiles.open(image_path, "rb") as f:
            file_data = await f.read()

        async with httpx.AsyncClient(timeout=60.0) as client:
            files = {"file": (image_path.split("/")[-1], file_data, "image/png")}
            data = {"messaging_product": "whatsapp", "type": "image/png"}
            upload_resp = await client.post(
                upload_url,
                headers={"Authorization": f"Bearer {self.access_token}"},
                data=data,
                files=files,
            )
            upload_resp.raise_for_status()
            media_id = upload_resp.json().get("id")
            if not media_id:
                logger.error("Media upload failed: %s", upload_resp.text)
                raise RuntimeError("WhatsApp media upload returned no media ID")

        # Step 2: Send message using media ID
        async with httpx.AsyncClient(timeout=30.0) as client:
            payload = {
                "messaging_product": "whatsapp",
                "to": to,
                "type": "image",
                "image": {"id": media_id},
            }
            if caption:
                payload["image"]["caption"] = caption[:1024]  # WhatsApp caption limit

            r = await client.post(
                f"{self.base_url}/messages",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return r.json()

    async def send_media_sequence(self, to: str, messages: list[dict]) -> None:
        """Send a sequence of text/image/interactive messages.

        Each message dict matches the output of research_formatter.build_research_messages().
        Sends sequentially with small delays to respect rate limits.
        """
        import asyncio
        for msg in messages:
            try:
                if msg["type"] == "text":
                    await self.send_text(to, msg["body"])
                elif msg["type"] == "image":
                    await self.send_image(to, str(msg["path"]), msg.get("caption", ""))
                elif msg["type"] == "interactive":
                    await self.send_interactive(to, msg["body"], msg["buttons"])
                await asyncio.sleep(0.5)  # rate-limit safety
            except Exception:
                logger.exception("Failed to send message in sequence: %s", msg.get("type"))
                # continue with next message rather than aborting the whole sequence

    @staticmethod
    def verify_signature(
        signature_header: Optional[str], body: bytes, app_secret: str
    ) -> bool:
        """Verify Meta's X-Hub-Signature-256 header on incoming webhooks."""
        if not signature_header or not signature_header.startswith("sha256="):
            return False
        expected = "sha256=" + hmac.new(
            app_secret.encode(), body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature_header)
