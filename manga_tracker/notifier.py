"""Discord webhook notifications over HTTPS."""

from __future__ import annotations

from typing import Optional

import requests


class NotificationError(RuntimeError):
    pass


def send_discord_notification(webhook_url: str, title: str, chapter: str, chapter_url: str) -> None:
    if not webhook_url:
        raise NotificationError("No Discord webhook URL is configured.")
    payload = {
        "username": "Manga Tracker",
        "embeds": [
            {
                "title": f"New chapter: {title}",
                "description": f"Chapter **{chapter}** is available.",
                "url": chapter_url or None,
                "color": 0x8B5CF6,
                "footer": {"text": "Manga Notification Tracker"},
            }
        ],
    }
    try:
        response = requests.post(webhook_url, json=payload, timeout=15)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise NotificationError(f"Discord webhook request failed: {exc}") from exc

