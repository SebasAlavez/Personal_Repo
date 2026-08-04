"""Release scraping with HTTP/BeautifulSoup and an optional Selenium fallback."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable, List, Optional, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup


@dataclass(frozen=True)
class Chapter:
    label: str
    url: str


class ScrapeError(RuntimeError):
    pass


DEFAULT_CHAPTER_PATTERN = re.compile(
    r"(?:chapter|chap\.?|ch\.?|episode|ep\.?)\s*#?\s*([0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)


def chapter_key(label: str) -> Tuple[int, Decimal, str]:
    """A stable comparison key for ordinary numeric chapters and special labels."""
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", label)
    if match:
        try:
            return (1, Decimal(match.group(1)), label.casefold())
        except InvalidOperation:
            pass
    return (0, Decimal("-1"), label.casefold())


def is_newer(candidate: str, previous: str) -> bool:
    if not previous:
        return False
    candidate_key, previous_key = chapter_key(candidate), chapter_key(previous)
    if candidate_key[0] and previous_key[0]:
        return candidate_key[1] > previous_key[1]
    return candidate.casefold() != previous.casefold()


def _compile_pattern(pattern: str) -> re.Pattern[str]:
    if not pattern.strip():
        return DEFAULT_CHAPTER_PATTERN
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ScrapeError(f"Invalid chapter regex: {exc}") from exc
    if compiled.groups < 1:
        raise ScrapeError("Chapter regex needs one capture group for the chapter label.")
    return compiled


def extract_chapters(html: str, base_url: str, selector: str = "", pattern: str = "") -> List[Chapter]:
    """Extract de-duplicated chapter candidates from link/card text and href values."""
    soup = BeautifulSoup(html, "html.parser")
    try:
        elements: Iterable = soup.select(selector) if selector.strip() else soup.find_all("a", href=True)
    except Exception as exc:
        raise ScrapeError(f"Invalid CSS selector: {exc}") from exc

    matcher = _compile_pattern(pattern)
    chapters: List[Chapter] = []
    seen = set()
    for element in elements:
        text = " ".join(element.stripped_strings)
        href = element.get("href", "") if hasattr(element, "get") else ""
        haystack = f"{text} {href}".strip()
        matched = matcher.search(haystack)
        if not matched:
            continue
        label = matched.group(1).strip()
        if not label:
            continue
        url = urljoin(base_url, href) if href else base_url
        unique = (label.casefold(), url)
        if unique not in seen:
            seen.add(unique)
            chapters.append(Chapter(label=label, url=url))
    return chapters


def fetch_html(url: str, use_selenium: bool = False) -> str:
    headers = {
        "User-Agent": "MangaNotificationTracker/1.0 (+local personal tracker)",
        "Accept": "text/html,application/xhtml+xml",
    }
    try:
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()
        return response.text
    except requests.RequestException as request_error:
        if not use_selenium:
            raise ScrapeError(f"HTTP request failed: {request_error}") from request_error

    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options

        options = Options()
        options.add_argument("--headless=new")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        driver = webdriver.Chrome(options=options)
        try:
            driver.set_page_load_timeout(30)
            driver.get(url)
            return driver.page_source
        finally:
            driver.quit()
    except Exception as selenium_error:
        raise ScrapeError(
            "HTTP request failed and Selenium fallback could not load the page: "
            f"{selenium_error}"
        ) from selenium_error


def get_latest_chapter(url: str, selector: str = "", pattern: str = "", use_selenium: bool = False) -> Chapter:
    html = fetch_html(url, use_selenium=use_selenium)
    chapters = extract_chapters(html, url, selector, pattern)
    if not chapters:
        raise ScrapeError("No chapters matched. Try a CSS selector or chapter regex.")
    return max(chapters, key=lambda chapter: chapter_key(chapter.label))

