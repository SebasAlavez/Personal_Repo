"""SQLite persistence for the Manga Notification Tracker."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    """Small repository layer; each operation uses a short-lived SQLite connection."""

    def __init__(self, database_path: Path):
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(str(self.path), timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self.connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS manga (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    source_url TEXT NOT NULL UNIQUE,
                    css_selector TEXT NOT NULL DEFAULT '',
                    chapter_regex TEXT NOT NULL DEFAULT '',
                    last_chapter TEXT NOT NULL DEFAULT '',
                    last_checked_at TEXT,
                    check_interval_minutes INTEGER NOT NULL DEFAULT 60,
                    notifications_enabled INTEGER NOT NULL DEFAULT 1,
                    selenium_enabled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS releases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    manga_id INTEGER NOT NULL REFERENCES manga(id) ON DELETE CASCADE,
                    chapter_label TEXT NOT NULL,
                    chapter_url TEXT NOT NULL DEFAULT '',
                    detected_at TEXT NOT NULL,
                    notified_at TEXT,
                    UNIQUE(manga_id, chapter_label)
                );

                CREATE TABLE IF NOT EXISTS notification_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    manga_id INTEGER REFERENCES manga(id) ON DELETE SET NULL,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            defaults = {
                "discord_webhook_url": "",
                "api_port": "8765",
                "poll_seconds": "60",
            }
            for key, value in defaults.items():
                connection.execute(
                    "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                    (key, value),
                )

    @staticmethod
    def _row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        return dict(row) if row is not None else None

    def list_manga(self) -> List[Dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM manga ORDER BY title COLLATE NOCASE"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_manga(self, manga_id: int) -> Optional[Dict[str, Any]]:
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM manga WHERE id = ?", (manga_id,)).fetchone()
        return self._row(row)

    def create_manga(self, values: Dict[str, Any]) -> Dict[str, Any]:
        now = utc_now()
        clean = self._clean_manga_values(values)
        with self.connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO manga (
                    title, source_url, css_selector, chapter_regex, check_interval_minutes,
                    notifications_enabled, selenium_enabled, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean["title"], clean["source_url"], clean["css_selector"],
                    clean["chapter_regex"], clean["check_interval_minutes"],
                    clean["notifications_enabled"], clean["selenium_enabled"], now, now,
                ),
            )
            manga_id = cursor.lastrowid
        return self.get_manga(int(manga_id))  # type: ignore[return-value]

    def update_manga(self, manga_id: int, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        existing = self.get_manga(manga_id)
        if not existing:
            return None
        merged = {**existing, **values}
        clean = self._clean_manga_values(merged)
        with self.connection() as connection:
            connection.execute(
                """
                UPDATE manga SET title = ?, source_url = ?, css_selector = ?, chapter_regex = ?,
                    check_interval_minutes = ?, notifications_enabled = ?, selenium_enabled = ?,
                    updated_at = ? WHERE id = ?
                """,
                (
                    clean["title"], clean["source_url"], clean["css_selector"],
                    clean["chapter_regex"], clean["check_interval_minutes"],
                    clean["notifications_enabled"], clean["selenium_enabled"], utc_now(), manga_id,
                ),
            )
        return self.get_manga(manga_id)

    @staticmethod
    def _clean_manga_values(values: Dict[str, Any]) -> Dict[str, Any]:
        title = str(values.get("title", "")).strip()
        source_url = str(values.get("source_url", "")).strip()
        if not title:
            raise ValueError("Title is required.")
        if not source_url.startswith(("http://", "https://")):
            raise ValueError("Source URL must start with http:// or https://.")
        try:
            interval = max(1, min(10080, int(values.get("check_interval_minutes", 60))))
        except (TypeError, ValueError) as exc:
            raise ValueError("Check interval must be a whole number of minutes.") from exc
        return {
            "title": title,
            "source_url": source_url,
            "css_selector": str(values.get("css_selector", "")).strip(),
            "chapter_regex": str(values.get("chapter_regex", "")).strip(),
            "check_interval_minutes": interval,
            "notifications_enabled": int(bool(values.get("notifications_enabled", True))),
            "selenium_enabled": int(bool(values.get("selenium_enabled", False))),
        }

    def delete_manga(self, manga_id: int) -> bool:
        with self.connection() as connection:
            cursor = connection.execute("DELETE FROM manga WHERE id = ?", (manga_id,))
        return cursor.rowcount > 0

    def update_check_result(self, manga_id: int, chapter_label: str, chapter_url: str) -> None:
        now = utc_now()
        with self.connection() as connection:
            connection.execute(
                "UPDATE manga SET last_chapter = ?, last_checked_at = ?, updated_at = ? WHERE id = ?",
                (chapter_label, now, now, manga_id),
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO releases(manga_id, chapter_label, chapter_url, detected_at)
                VALUES (?, ?, ?, ?)
                """,
                (manga_id, chapter_label, chapter_url, now),
            )

    def touch_checked(self, manga_id: int) -> None:
        with self.connection() as connection:
            connection.execute(
                "UPDATE manga SET last_checked_at = ?, updated_at = ? WHERE id = ?",
                (utc_now(), utc_now(), manga_id),
            )

    def mark_notified(self, manga_id: int, chapter_label: str) -> None:
        with self.connection() as connection:
            connection.execute(
                "UPDATE releases SET notified_at = ? WHERE manga_id = ? AND chapter_label = ?",
                (utc_now(), manga_id, chapter_label),
            )

    def add_log(self, event_type: str, message: str, manga_id: Optional[int] = None) -> None:
        with self.connection() as connection:
            connection.execute(
                "INSERT INTO notification_log(manga_id, event_type, message, created_at) VALUES (?, ?, ?, ?)",
                (manga_id, event_type, message, utc_now()),
            )

    def recent_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connection() as connection:
            rows = connection.execute(
                """
                SELECT notification_log.*, manga.title AS manga_title
                FROM notification_log LEFT JOIN manga ON manga.id = notification_log.manga_id
                ORDER BY notification_log.id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_settings(self) -> Dict[str, str]:
        with self.connection() as connection:
            rows = connection.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def update_settings(self, values: Dict[str, Any]) -> Dict[str, str]:
        allowed = {"discord_webhook_url", "api_port", "poll_seconds"}
        with self.connection() as connection:
            for key, value in values.items():
                if key in allowed:
                    connection.execute(
                        "INSERT INTO settings(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, str(value).strip()),
                    )
        return self.get_settings()

