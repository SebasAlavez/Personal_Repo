"""Tkinter entry point for Manga Notification Tracker."""

from __future__ import annotations

import queue
import sqlite3
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Dict, Optional

from manga_tracker.api import LocalApiServer
from manga_tracker.database import Database
from manga_tracker.notifier import NotificationError, send_discord_notification
from manga_tracker.service import TrackerService


APP_DIR = Path(__file__).resolve().parent
DATABASE_PATH = APP_DIR / "data" / "manga_tracker.sqlite3"


class MangaTrackerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Manga Notification Tracker")
        self.geometry("1120x730")
        self.minsize(900, 600)
        self.events: "queue.Queue[tuple[str, str, Optional[int]]]" = queue.Queue()
        self.database = Database(DATABASE_PATH)
        self.service = TrackerService(self.database, self._on_service_event)
        self.api = LocalApiServer(self.database, self.service)
        self.selected_id: Optional[int] = None
        self.check_in_progress = False
        self._configure_style()
        self._build_ui()
        self._start_api()
        self.refresh()
        self._load_recent_logs()
        self.after(400, self._drain_events)
        self.after(60_000, self._check_due)
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _configure_style(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        # Explicit colors keep the interface readable on the older macOS Tk runtime,
        # whose automatic dark-mode colors can render ttk widgets as blank panels.
        page = "#F6F7FB"
        panel = "#FFFFFF"
        ink = "#182033"
        muted = "#596579"
        border = "#D9DFEA"
        accent = "#6D4AFF"
        self.configure(background=page)
        style.configure(".", background=page, foreground=ink, font=("TkDefaultFont", 11))
        style.configure("TFrame", background=page)
        style.configure("TLabel", background=page, foreground=ink)
        style.configure("TButton", background="#E8EBF2", foreground=ink, bordercolor=border, padding=(10, 6))
        style.map("TButton", background=[("active", "#DDE2EC")])
        style.configure("TEntry", fieldbackground=panel, foreground=ink, bordercolor=border, padding=6)
        style.configure("TCheckbutton", background=page, foreground=ink)
        style.configure("TLabelframe", background=page, bordercolor=border)
        style.configure("TLabelframe.Label", background=page, foreground=muted)
        style.configure("Treeview", background=panel, fieldbackground=panel, foreground=ink, rowheight=30, bordercolor=border)
        style.configure("Treeview.Heading", background="#E8EBF2", foreground=ink, relief="flat", padding=(8, 7))
        style.map("Treeview", background=[("selected", "#E6E0FF")], foreground=[("selected", ink)])
        style.configure("Header.TLabel", font=("TkDefaultFont", 18, "bold"))
        style.configure("Subtle.TLabel", foreground=muted)
        style.configure("Accent.TButton", font=("TkDefaultFont", 10, "bold"), background=accent, foreground="#FFFFFF", bordercolor=accent)
        style.map("Accent.TButton", background=[("active", "#5635D4")])

    def _build_ui(self) -> None:
        wrapper = ttk.Frame(self, padding=18)
        wrapper.pack(fill="both", expand=True)
        header = ttk.Frame(wrapper)
        header.pack(fill="x", pady=(0, 14))
        ttk.Label(header, text="Manga Notification Tracker", style="Header.TLabel").pack(side="left")
        self.api_label = ttk.Label(header, style="Subtle.TLabel")
        self.api_label.pack(side="right")

        # A regular frame is intentionally used instead of ttk.PanedWindow here:
        # older macOS Tk builds can draw its child panes but omit their contents.
        body = ttk.Frame(wrapper)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body, padding=(0, 0, 14, 0))
        right = ttk.Frame(body, width=390)
        left.pack(side="left", fill="both", expand=True)
        right.pack(side="right", fill="y")

        toolbar = ttk.Frame(left)
        toolbar.pack(fill="x", pady=(0, 8))
        ttk.Button(toolbar, text="Add manga", command=self.new_manga, style="Accent.TButton").pack(side="left")
        ttk.Button(toolbar, text="Check now", command=self.check_selected).pack(side="left", padx=6)
        ttk.Button(toolbar, text="Refresh", command=self.refresh).pack(side="left")
        ttk.Button(toolbar, text="Settings", command=self.open_settings).pack(side="right")

        columns = ("title", "chapter", "last_checked", "interval", "notify")
        self.tree = ttk.Treeview(left, columns=columns, show="headings", selectmode="browse")
        headings = {
            "title": ("Title", 220), "chapter": ("Latest chapter", 120),
            "last_checked": ("Last checked (UTC)", 180), "interval": ("Every", 70),
            "notify": ("Notify", 65),
        }
        for key, (label, width) in headings.items():
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, minwidth=60, anchor="w")
        scrollbar = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._load_selected)

        ttk.Label(right, text="Subscription", style="Header.TLabel").pack(anchor="w", pady=(0, 8))
        form = ttk.Frame(right)
        form.pack(fill="x")
        self.fields: Dict[str, tk.Variable] = {
            "title": tk.StringVar(), "source_url": tk.StringVar(), "css_selector": tk.StringVar(),
            "chapter_regex": tk.StringVar(), "check_interval_minutes": tk.StringVar(value="60"),
            "notifications_enabled": tk.BooleanVar(value=True), "selenium_enabled": tk.BooleanVar(value=False),
        }
        entries = [
            ("Title", "title"),
            ("Release page URL", "source_url"),
            ("CSS selector (optional)", "css_selector"),
            ("Chapter regex (optional)", "chapter_regex"),
            ("Check interval (minutes)", "check_interval_minutes"),
        ]
        for row, (label, key) in enumerate(entries):
            ttk.Label(form, text=label).grid(row=row * 2, column=0, sticky="w", pady=(7, 1))
            ttk.Entry(form, textvariable=self.fields[key]).grid(row=row * 2 + 1, column=0, sticky="ew")
        form.columnconfigure(0, weight=1)
        ttk.Checkbutton(form, text="Send Discord notifications", variable=self.fields["notifications_enabled"]).grid(
            row=10, column=0, sticky="w", pady=(10, 2)
        )
        ttk.Checkbutton(form, text="Use Selenium fallback if HTTP fails", variable=self.fields["selenium_enabled"]).grid(
            row=11, column=0, sticky="w"
        )
        actions = ttk.Frame(right)
        actions.pack(fill="x", pady=12)
        ttk.Button(actions, text="Save", command=self.save_manga, style="Accent.TButton").pack(side="left")
        ttk.Button(actions, text="Delete", command=self.delete_selected).pack(side="left", padx=6)
        ttk.Button(actions, text="Clear", command=self.new_manga).pack(side="left")

        log_frame = ttk.LabelFrame(wrapper, text="Activity", padding=8)
        log_frame.pack(fill="both", expand=False, pady=(14, 0))
        self.log = tk.Text(
            log_frame, height=8, state="disabled", wrap="word", background="#FFFFFF",
            foreground="#182033", insertbackground="#182033", relief="flat", highlightthickness=0,
        )
        self.log.pack(fill="both", expand=True)

    def _start_api(self) -> None:
        settings = self.database.get_settings()
        try:
            port = int(settings.get("api_port", "8765"))
            self.api.start(port)
            self.api_label.configure(text=f"Local API: http://127.0.0.1:{port}/api")
        except (OSError, ValueError) as exc:
            self.api_label.configure(text="Local API unavailable")
            self._append_log(f"Could not start local API: {exc}")

    def _on_service_event(self, event_type: str, message: str, manga_id: Optional[int]) -> None:
        self.events.put((event_type, message, manga_id))

    def _drain_events(self) -> None:
        while True:
            try:
                event_type, message, _ = self.events.get_nowait()
            except queue.Empty:
                break
            if event_type == "__refresh__":
                self.refresh()
            else:
                self._append_log(message)
        self.after(400, self._drain_events)

    def _append_log(self, message: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("1.0", f"{message}\n")
        self.log.configure(state="disabled")

    def _load_recent_logs(self) -> None:
        recent = list(reversed(self.database.recent_logs(30)))
        for event in recent:
            self._append_log(event["message"])

    def refresh(self) -> None:
        selected = self.selected_id
        for item in self.tree.get_children():
            self.tree.delete(item)
        for manga in self.database.list_manga():
            self.tree.insert(
                "", "end", iid=str(manga["id"]), values=(
                    manga["title"], manga["last_chapter"] or "—", manga["last_checked_at"] or "Never",
                    f"{manga['check_interval_minutes']}m", "Yes" if manga["notifications_enabled"] else "No",
                )
            )
        if selected and self.tree.exists(str(selected)):
            self.tree.selection_set(str(selected))

    def _load_selected(self, _: Any = None) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        manga = self.database.get_manga(int(selection[0]))
        if not manga:
            return
        self.selected_id = manga["id"]
        for key, variable in self.fields.items():
            value = manga.get(key, "")
            if isinstance(variable, tk.BooleanVar):
                variable.set(bool(value))
            else:
                variable.set(str(value))

    def new_manga(self) -> None:
        self.selected_id = None
        self.tree.selection_remove(self.tree.selection())
        defaults = {"check_interval_minutes": "60", "notifications_enabled": True, "selenium_enabled": False}
        for key, variable in self.fields.items():
            variable.set(defaults.get(key, ""))

    def _form_values(self) -> Dict[str, Any]:
        return {key: value.get() for key, value in self.fields.items()}

    def save_manga(self) -> None:
        try:
            if self.selected_id:
                manga = self.database.update_manga(self.selected_id, self._form_values())
            else:
                manga = self.database.create_manga(self._form_values())
            self.selected_id = manga["id"] if manga else None
            self.refresh()
            self._append_log(f"Saved {manga['title']}.")
        except (ValueError, sqlite3.IntegrityError) as exc:
            messagebox.showerror("Could not save manga", str(exc), parent=self)

    def delete_selected(self) -> None:
        if not self.selected_id:
            messagebox.showinfo("Select a manga", "Choose a subscription to delete.", parent=self)
            return
        manga = self.database.get_manga(self.selected_id)
        if not manga or not messagebox.askyesno("Delete subscription", f"Delete {manga['title']}?", parent=self):
            return
        self.database.delete_manga(self.selected_id)
        self._append_log(f"Deleted {manga['title']}.")
        self.new_manga()
        self.refresh()

    def check_selected(self) -> None:
        if not self.selected_id:
            messagebox.showinfo("Select a manga", "Choose a subscription to check.", parent=self)
            return
        self._run_check(lambda: self.service.check_manga(self.selected_id))

    def _check_due(self) -> None:
        self._run_check(self.service.check_due_manga, quiet=True)
        self.after(60_000, self._check_due)

    def _run_check(self, operation: Any, quiet: bool = False) -> None:
        if self.check_in_progress:
            return
        self.check_in_progress = True

        def worker() -> None:
            try:
                operation()
            except Exception as exc:
                self.events.put(("error", f"Check failed: {exc}", None))
            finally:
                self.check_in_progress = False
                self.events.put(("__refresh__", "", None))

        if not quiet:
            self._append_log("Checking for new chapters…")
        threading.Thread(target=worker, daemon=True, name="chapter-check").start()

    def open_settings(self) -> None:
        settings = self.database.get_settings()
        dialog = tk.Toplevel(self)
        dialog.title("Settings")
        dialog.transient(self)
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)
        webhook = tk.StringVar(value=settings.get("discord_webhook_url", ""))
        port = tk.StringVar(value=settings.get("api_port", "8765"))
        ttk.Label(frame, text="Discord webhook URL").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, width=52, textvariable=webhook, show="").grid(row=1, column=0, sticky="ew", pady=(2, 10))
        ttk.Label(frame, text="Local REST API port (restart app after changing)").grid(row=2, column=0, sticky="w")
        ttk.Entry(frame, width=16, textvariable=port).grid(row=3, column=0, sticky="w", pady=(2, 14))
        buttons = ttk.Frame(frame)
        buttons.grid(row=4, column=0, sticky="e")

        def save() -> None:
            try:
                api_port = int(port.get())
                if not 1 <= api_port <= 65535:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid port", "Enter a port from 1 to 65535.", parent=dialog)
                return
            self.database.update_settings({"discord_webhook_url": webhook.get(), "api_port": api_port})
            self._append_log("Settings saved.")
            dialog.destroy()

        def test_webhook() -> None:
            try:
                send_discord_notification(webhook.get().strip(), "Manga Tracker", "test", "")
                messagebox.showinfo("Webhook sent", "A test message was sent to Discord.", parent=dialog)
            except NotificationError as exc:
                messagebox.showerror("Webhook failed", str(exc), parent=dialog)

        ttk.Button(buttons, text="Test webhook", command=test_webhook).pack(side="left", padx=6)
        ttk.Button(buttons, text="Save", command=save, style="Accent.TButton").pack(side="left")

    def _close(self) -> None:
        self.api.stop()
        self.destroy()


def run_browser_dashboard() -> None:
    """Run the reliable browser UI used by the default launcher.

    The original Tkinter interface remains above for development/reference, but
    some macOS system-Tk builds render themed widgets as empty panels. Serving
    the same local REST backend to a browser avoids that platform limitation.
    """
    database = Database(DATABASE_PATH)
    service = TrackerService(database)
    port_value = database.get_settings().get("api_port", "8765")
    try:
        port = int(port_value)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        port = 8765
        database.update_settings({"api_port": port})

    server = LocalApiServer(database, service, static_directory=APP_DIR / "web")
    try:
        server.start(port)
    except OSError as exc:
        raise SystemExit(f"Could not start the local dashboard on port {port}: {exc}") from exc

    url = f"http://127.0.0.1:{port}"
    print(f"Manga Notification Tracker is running at {url}")
    print("Keep this terminal open while using the dashboard. Press Control-C to stop it.")
    webbrowser.open(url, new=2)

    stop_event = threading.Event()

    def monitor_due_releases() -> None:
        while not stop_event.wait(60):
            try:
                service.check_due_manga()
            except Exception as exc:
                database.add_log("error", f"Background check failed: {exc}")

    threading.Thread(target=monitor_due_releases, name="release-monitor", daemon=True).start()
    try:
        while True:
            stop_event.wait(3600)
    except KeyboardInterrupt:
        print("\nStopping Manga Notification Tracker…")
    finally:
        stop_event.set()
        server.stop()


if __name__ == "__main__":
    run_browser_dashboard()
