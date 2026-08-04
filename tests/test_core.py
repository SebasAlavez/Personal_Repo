"""Fast offline checks for the repository and HTML parser."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from manga_tracker.database import Database
from manga_tracker.scraper import Chapter, extract_chapters, is_newer
from manga_tracker.service import TrackerService


class DatabaseTests(unittest.TestCase):
    def test_crud(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Database(Path(directory) / "tracker.sqlite3")
            created = database.create_manga({"title": "Example", "source_url": "https://example.com/releases"})
            self.assertEqual(created["title"], "Example")
            updated = database.update_manga(created["id"], {"title": "Updated"})
            self.assertEqual(updated["title"], "Updated")
            self.assertTrue(database.delete_manga(created["id"]))


class ScraperTests(unittest.TestCase):
    def test_extracts_and_orders_chapters(self):
        html = '<a href="/c/12">Chapter 12</a><a href="/c/12-5">Ch. 12.5</a>'
        chapters = extract_chapters(html, "https://example.com/releases")
        self.assertEqual([chapter.label for chapter in chapters], ["12", "12.5"])
        self.assertEqual(chapters[0].url, "https://example.com/c/12")
        self.assertTrue(is_newer("12.5", "12"))
        self.assertFalse(is_newer("12", "12.5"))


class ServiceTests(unittest.TestCase):
    def test_older_result_never_regresses_known_chapter(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Database(Path(directory) / "tracker.sqlite3")
            manga = database.create_manga({"title": "Example", "source_url": "https://example.com/releases"})
            database.update_check_result(manga["id"], "12.5", "https://example.com/c/12-5")
            service = TrackerService(database)
            with patch("manga_tracker.service.get_latest_chapter", return_value=Chapter("12", "https://example.com/c/12")):
                result = service.check_manga(manga["id"])
            self.assertEqual(result["status"], "unchanged")
            self.assertEqual(database.get_manga(manga["id"])["last_chapter"], "12.5")


if __name__ == "__main__":
    unittest.main()
