"""Business logic for monitoring releases and posting notifications."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from .database import Database
from .notifier import NotificationError, send_discord_notification
from .scraper import ScrapeError, get_latest_chapter, is_newer

EventCallback = Callable[[str, str, Optional[int]], None]


class TrackerService:
    def __init__(self, database: Database, event_callback: Optional[EventCallback] = None):
        self.database = database
        self.event_callback = event_callback

    def _event(self, event_type: str, message: str, manga_id: Optional[int] = None) -> None:
        self.database.add_log(event_type, message, manga_id)
        if self.event_callback:
            self.event_callback(event_type, message, manga_id)

    def check_manga(self, manga_id: int) -> Dict[str, Any]:
        manga = self.database.get_manga(manga_id)
        if not manga:
            raise ValueError("Manga not found.")
        try:
            latest = get_latest_chapter(
                manga["source_url"], manga["css_selector"], manga["chapter_regex"],
                bool(manga["selenium_enabled"]),
            )
        except ScrapeError as exc:
            self.database.touch_checked(manga_id)
            self._event("error", f"{manga['title']}: {exc}", manga_id)
            return {"status": "error", "message": str(exc), "manga_id": manga_id}

        previous = manga["last_chapter"]
        if not previous:
            self.database.update_check_result(manga_id, latest.label, latest.url)
            message = f"{manga['title']}: initialized at chapter {latest.label}."
            self._event("initialized", message, manga_id)
            return {"status": "initialized", "chapter": latest.label, "message": message}
        if not is_newer(latest.label, previous):
            # Keep the known high-water mark when a source temporarily shows an older page.
            self.database.touch_checked(manga_id)
            message = f"{manga['title']}: no new chapter (latest {latest.label})."
            self._event("unchanged", message, manga_id)
            return {"status": "unchanged", "chapter": latest.label, "message": message}

        self.database.update_check_result(manga_id, latest.label, latest.url)
        message = f"{manga['title']}: new chapter {latest.label} found."
        if manga["notifications_enabled"]:
            webhook = self.database.get_settings().get("discord_webhook_url", "")
            try:
                send_discord_notification(webhook, manga["title"], latest.label, latest.url)
                self.database.mark_notified(manga_id, latest.label)
                message += " Discord notification sent."
            except NotificationError as exc:
                message += f" Discord notification failed: {exc}"
                self._event("notification_error", message, manga_id)
                return {"status": "notification_error", "chapter": latest.label, "message": message}
        self._event("new_chapter", message, manga_id)
        return {"status": "new_chapter", "chapter": latest.label, "message": message}

    def due_manga(self) -> List[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        due: List[Dict[str, Any]] = []
        for manga in self.database.list_manga():
            last_checked = manga["last_checked_at"]
            if not last_checked:
                due.append(manga)
                continue
            try:
                last = datetime.fromisoformat(last_checked)
            except ValueError:
                due.append(manga)
                continue
            if now >= last + timedelta(minutes=manga["check_interval_minutes"]):
                due.append(manga)
        return due

    def check_due_manga(self) -> List[Dict[str, Any]]:
        return [self.check_manga(manga["id"]) for manga in self.due_manga()]
