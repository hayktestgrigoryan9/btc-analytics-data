"""Send a message to a Telegram channel via the Bot API.

We use plain ``requests`` instead of pulling in ``python-telegram-bot``
because we only need a single one-shot HTTP call per run.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

import requests

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 4096


class TelegramSendError(Exception):
    """Raised when the Telegram Bot API returns an error."""


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    text: str,
    parse_mode: str = "HTML",
    disable_web_page_preview: bool = True,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    """POST a message to ``sendMessage`` and return the JSON response.

    Long messages (>4096 chars) are split across multiple calls automatically.
    """
    if not text:
        raise ValueError("Cannot send an empty message")

    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    chunks = _chunk_text(text, MAX_MESSAGE_LENGTH)
    last_response: Dict[str, Any] = {}

    for idx, chunk in enumerate(chunks, start=1):
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        response = requests.post(url, json=payload, timeout=timeout)
        try:
            data = response.json()
        except ValueError as exc:
            raise TelegramSendError(
                f"Telegram returned non-JSON: status={response.status_code} body={response.text[:200]}"
            ) from exc

        if not response.ok or not data.get("ok"):
            raise TelegramSendError(
                f"Telegram sendMessage failed (chunk {idx}/{len(chunks)}): {data}"
            )
        last_response = data
        logger.info("Sent Telegram message chunk %d/%d", idx, len(chunks))

    return last_response


def _chunk_text(text: str, max_length: int) -> list[str]:
    """Split ``text`` into chunks <= ``max_length`` chars on newline boundaries."""
    if len(text) <= max_length:
        return [text]
    lines = text.split("\n")
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in lines:
        line_len = len(line) + 1  # account for the newline we'll re-add
        if current_len + line_len > max_length and current:
            chunks.append("\n".join(current))
            current = [line]
            current_len = line_len
        else:
            current.append(line)
            current_len += line_len
    if current:
        chunks.append("\n".join(current))
    return chunks
