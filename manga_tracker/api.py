"""A deliberately small localhost-only REST API."""

from __future__ import annotations

import json
import mimetypes
import sqlite3
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from .database import Database
from .service import TrackerService


class LocalApiServer:
    def __init__(self, database: Database, service: TrackerService, static_directory: Optional[Path] = None):
        self.database = database
        self.service = service
        self.static_directory = Path(static_directory).resolve() if static_directory else None
        self.server: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[Thread] = None

    @property
    def address(self) -> Optional[Tuple[str, int]]:
        return self.server.server_address if self.server else None

    def start(self, port: int) -> None:
        if self.server:
            return
        database, service, static_directory = self.database, self.service, self.static_directory

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send(self, status: HTTPStatus, payload: Any) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _send_file(self, filename: str) -> bool:
                if not static_directory:
                    return False
                candidate = (static_directory / filename).resolve()
                if static_directory not in candidate.parents or not candidate.is_file():
                    return False
                content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
                body = candidate.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", f"{content_type}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return True

            def _body(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    value = json.loads(raw.decode("utf-8"))
                except json.JSONDecodeError as exc:
                    raise ValueError("Request body must be valid JSON.") from exc
                if not isinstance(value, dict):
                    raise ValueError("Request JSON must be an object.")
                return value

            def _manga_id(self, path: str) -> Optional[int]:
                segments = path.strip("/").split("/")
                if len(segments) >= 3 and segments[:2] == ["api", "manga"]:
                    try:
                        return int(segments[2])
                    except ValueError:
                        return None
                return None

            def do_GET(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path in {"/", "/index.html"} and self._send_file("index.html"):
                    return
                if path in {"/app.js", "/styles.css"} and self._send_file(path.lstrip("/")):
                    return
                if path == "/health":
                    self._send(HTTPStatus.OK, {"status": "ok"})
                elif path == "/api":
                    self._send(HTTPStatus.OK, {"endpoints": ["/health", "/api/manga", "/api/settings"]})
                elif path == "/api/manga":
                    self._send(HTTPStatus.OK, database.list_manga())
                elif path == "/api/settings":
                    self._send(HTTPStatus.OK, database.get_settings())
                else:
                    manga_id = self._manga_id(path)
                    manga = database.get_manga(manga_id) if manga_id else None
                    if manga:
                        self._send(HTTPStatus.OK, manga)
                    else:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Not found"})

            def do_POST(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                try:
                    body = self._body()
                    if path == "/api/manga":
                        self._send(HTTPStatus.CREATED, database.create_manga(body))
                        return
                    if path.endswith("/check"):
                        manga_id = self._manga_id(path.rsplit("/check", 1)[0])
                        if not manga_id:
                            self._send(HTTPStatus.NOT_FOUND, {"error": "Manga not found"})
                            return
                        self._send(HTTPStatus.OK, service.check_manga(manga_id))
                        return
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                except (ValueError, sqlite3.IntegrityError) as exc:  # type: ignore[name-defined]
                    self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

            def do_PUT(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                try:
                    body = self._body()
                    if path == "/api/settings":
                        self._send(HTTPStatus.OK, database.update_settings(body))
                        return
                    manga_id = self._manga_id(path)
                    if not manga_id:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                        return
                    manga = database.update_manga(manga_id, body)
                    if manga:
                        self._send(HTTPStatus.OK, manga)
                    else:
                        self._send(HTTPStatus.NOT_FOUND, {"error": "Manga not found"})
                except ValueError as exc:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                except Exception as exc:
                    self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

            def do_DELETE(self) -> None:  # noqa: N802
                manga_id = self._manga_id(urlparse(self.path).path)
                if manga_id and database.delete_manga(manga_id):
                    self._send(HTTPStatus.NO_CONTENT, {})
                else:
                    self._send(HTTPStatus.NOT_FOUND, {"error": "Manga not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.thread = Thread(target=self.server.serve_forever, name="local-rest-api", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread:
            self.thread.join(timeout=2)
            self.thread = None
