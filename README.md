# Manga Notification Tracker

A local browser dashboard for tracking manga chapter uploads from URLs you choose. It includes:

- a responsive CRUD dashboard for manga subscriptions;
- SQLite storage (created locally, with no account required);
- HTTP + BeautifulSoup chapter detection, with an optional Selenium fallback;
- Discord webhook notifications; and
- a small local REST API for automations or companion clients.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

The database is created at `data/manga_tracker.sqlite3`. Running `app.py` opens the dashboard in your usual browser; keep the terminal open while using it. Open **Settings** to paste a Discord webhook URL and choose the local API port. The API is bound to `127.0.0.1`, so it is not exposed to your network.

## Tracking a site

1. Click **Add manga**, provide a title and the page that lists releases, then save.
2. Click **Check now** to test it. When a newer chapter is found, it is recorded and (when enabled) sent to Discord.
3. Set a CSS selector if the site needs one. It should select the chapter links or cards, e.g. `div.chapter-list a`.
4. Optionally supply a regex with a capture group for the chapter number, e.g. `Chapter\s+(\d+(?:\.\d+)?)`.

The generic detector looks for common `Chapter 123` / `Ch. 123` patterns in links. A site-specific selector or regex will always be more reliable. Only scrape sites whose terms and policies allow it.

## Local REST API

With the app open, API docs are available at `http://127.0.0.1:8765/api` (or the port in Settings).

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/health` | API health check |
| GET, POST | `/api/manga` | List or create tracked manga |
| GET, PUT, DELETE | `/api/manga/{id}` | Read, update, or delete one title |
| POST | `/api/manga/{id}/check` | Check one title immediately |
| GET, PUT | `/api/settings` | Read or update app settings |

For POST and PUT requests, send JSON with `Content-Type: application/json`.

## Notes

- The initial check establishes the latest known chapter without generating a notification; later newer chapters notify you.
- The Selenium option is a fallback for JavaScript-rendered pages. It requires a local browser and compatible driver; the built-in HTTP checker is used otherwise.
- A Discord webhook is sensitive. It remains in your local SQLite database and is never sent anywhere except Discord when a notification is posted.
