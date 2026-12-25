"""FB AutoPost Desktop — premium control center for Facebook Page automation.

Features:
- Facebook Page Connect (App ID, App Secret / Client Secret, Page Token)
- Content YAML editor (Page, content pillars, weekly calendar, auto-publish, schedule)
- Draft generation, visual approval preview, editable caption, one-click publish/schedule
- Facebook-native scheduling + hands-free Auto-Pilot
- AI voice-over Reels (TTS) with narration script preview
- Insights dashboard, Post Library, Advanced Tools & private backups
- Dark professional UI with toasts, menu bar and saved window state
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageTk

from . import analytics, bridge, pages, theme
from .credentials import load_credentials
from .paths import prepare_root

root = prepare_root()  # must run before importing src / main / bridge

from src.config import mask  # noqa: E402
from src.reels import voice_script as build_voice_script  # noqa: E402

APP_TITLE = "FB AutoPost"
APP_SUBTITLE = "Facebook Page Automation Studio"
VERSION = "2.0.0"

PAGES = [
    ("dashboard", "Dashboard", "Live overview, token health and quick actions"),
    ("connect", "Facebook Connect", "App ID, Client Secret & Page Token"),
    ("yaml", "Content YAML", "Page, content plan, auto-publish & schedule"),
    ("approve", "Create & Approve", "Generate, review and publish a post"),
    ("schedule", "Schedule", "Auto-publish on Facebook's servers + Auto-Pilot"),
    ("reels", "Voice Reels", "AI voice-over narrated Reels"),
    ("insights", "Insights", "Activity charts and performance breakdown"),
    ("library", "Post Library", "Browse, search, export and manage history"),
    ("tools", "Advanced Tools", "CLI console, backups and diagnostics"),
    ("settings", "Settings", "AI providers and account preferences"),
    ("logs", "Logs", "Live activity and error log"),
]

UI_STATE_FILE = root / "data" / "ui.json"


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.ui = self._load_ui_state()
        # Restore this user's last selected Page profile (each Page has its own config.yaml).
        try:
            pages.set_active(self.ui.get("active_page", ""))
        except Exception:
            pages.set_active(None)

        self.title(f"{APP_TITLE} — {APP_SUBTITLE}")
        self.geometry(self.ui.get("geometry", "1240x820"))
        self.minsize(1020, 700)
        self.configure(bg=theme.BG)
        try:
            self.iconbitmap(self._icon_path())
        except Exception:
            pass

        theme.setup_style(self)
        self.runner = bridge.JobRunner(self)
        self.page_frames: dict[str, ttk.Frame] = {}
        self.nav_buttons: dict[str, theme.NavButton] = {}
        self.current_page = "dashboard"
        self.current_draft: dict | None = None
        self._preview_img: ImageTk.PhotoImage | None = None
        self._status_after: str | None = None
        self._last_token_debug: dict = {}
        self._autopilot_interval_ms = int(self.ui.get("autopilot_minutes", 5)) * 60_000
        # Battery saver: background checks only run while the window is visible.
        self.battery_saver = tk.BooleanVar(value=bool(self.ui.get("battery_saver", True)))
        self._log_timer: str | None = None
        self._autopilot_timer: str | None = None
        self._window_visible = True

        self._build_menu()
        self._build_layout()
        self._refresh_page_switch()
        self._refresh_pages()
        self.select_page(self.ui.get("last_page", "dashboard"))
        self.refresh_status()
        self.bind("<Control-g>", lambda _e: self.generate_clicked())
        self.bind("<Control-Return>", lambda _e: self.publish_now_clicked())
        self.bind("<Map>", lambda _e: self._on_visibility(True))
        self.bind("<Unmap>", lambda _e: self._on_visibility(False))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._sync_timers()

    # ------------------------------------------------------------------ #
    # State & chrome
    # ------------------------------------------------------------------ #
    @staticmethod
    def _load_ui_state() -> dict:
        try:
            return json.loads(UI_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_ui_state(self) -> None:
        try:
            UI_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            UI_STATE_FILE.write_text(json.dumps({
                "geometry": self.geometry(),
                "last_page": self.current_page,
                "autopilot_minutes": self._autopilot_interval_ms // 60_000,
                "active_page": pages.active_slug(),
                "battery_saver": bool(self.battery_saver.get()),
                "autopilot": bool(getattr(self, "autopilot_var", None)
                                  and self.autopilot_var.get()),
            }, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _on_close(self) -> None:
        self._save_ui_state()
        self.destroy()

    @staticmethod
    def _icon_path() -> str:
        candidate = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "assets" / "app.ico"
        return str(candidate) if candidate.is_file() else ""

    def _build_menu(self) -> None:
        menubar = tk.Menu(self, bg=theme.SURFACE, fg=theme.TEXT, activebackground=theme.ACCENT,
                          activeforeground="#FFFFFF", relief="flat")
        self.config(menu=menubar)
        file_menu = tk.Menu(menubar, tearoff=0, bg=theme.SURFACE, fg=theme.TEXT,
                            activebackground=theme.ACCENT)
        file_menu.add_command(label="Open Data Folder", command=self.open_data_folder)
        file_menu.add_command(label="Backup Now (.zip)", command=self.backup_now)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._on_close)
        menubar.add_cascade(label="File", menu=file_menu)

        go = tk.Menu(menubar, tearoff=0, bg=theme.SURFACE, fg=theme.TEXT,
                     activebackground=theme.ACCENT)
        for key, label, _ in PAGES:
            go.add_command(label=label, command=lambda k=key: self.select_page(k))
        menubar.add_cascade(label="Navigate", menu=go)

        help_menu = tk.Menu(menubar, tearoff=0, bg=theme.SURFACE, fg=theme.TEXT,
                            activebackground=theme.ACCENT)
        help_menu.add_command(label="Setup Guide (DESKTOP_APP.md)", command=self.open_guide)
        help_menu.add_command(label=f"About FB AutoPost v{VERSION}", command=self.show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

    def _build_layout(self) -> None:
        shell = ttk.Frame(self, style="TFrame")
        shell.pack(fill="both", expand=True)

        sidebar = ttk.Frame(shell, style="Sidebar.TFrame", width=232)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        brand = ttk.Frame(sidebar, style="Sidebar.TFrame")
        brand.pack(fill="x", padx=16, pady=(20, 18))
        badge = tk.Canvas(brand, width=40, height=40, bg=theme.ACCENT, highlightthickness=0)
        badge.pack(side="left")
        badge.create_text(20, 20, text="f", fill="#FFFFFF", font=(theme.FONT, 23, "bold"))
        title_box = ttk.Frame(brand, style="Sidebar.TFrame")
        title_box.pack(side="left", padx=(11, 0))
        tk.Label(title_box, text=APP_TITLE, bg="#0E1520", fg=theme.TEXT,
                 font=theme.font(14, True)).pack(anchor="w")
        tk.Label(title_box, text=f"STUDIO  v{VERSION}", bg="#0E1520", fg=theme.ACCENT_HOVER,
                 font=theme.font(8, True)).pack(anchor="w")

        tk.Frame(sidebar, height=1, bg=theme.BORDER_SOFT, highlightthickness=0).pack(fill="x", padx=16)

        nav_holder = ttk.Frame(sidebar, style="Sidebar.TFrame")
        nav_holder.pack(fill="x", padx=10, pady=(14, 0))
        for key, label, _ in PAGES:
            btn = theme.NavButton(nav_holder, key, label, lambda k=key: self.select_page(k))
            btn.pack(fill="x", pady=1)
            self.nav_buttons[key] = btn

        footer = ttk.Frame(sidebar, style="Sidebar.TFrame")
        footer.pack(side="bottom", fill="x", padx=16, pady=(0, 16))
        self.conn_indicator = tk.Label(footer, text="●  Not connected", bg="#0E1520",
                                       fg=theme.DANGER, font=theme.font(10, True), anchor="w")
        self.conn_indicator.pack(fill="x", pady=(8, 4))
        self.eco_label = tk.Label(footer, text="Eco Mode - low battery use",
                                  bg="#0E1520", fg=theme.ACCENT_HOVER,
                                  font=theme.font(8), anchor="w")
        self.eco_label.pack(fill="x", pady=(2, 4))
        tk.Label(footer, text="Official Meta Graph API\nNo password • No scraping",
                 bg="#0E1520", fg=theme.MUTED, font=theme.font(8),
                 justify="left").pack(anchor="w")

        main = ttk.Frame(shell, style="TFrame")
        main.pack(side="left", fill="both", expand=True)

        header = ttk.Frame(main, style="Header.TFrame")
        header.pack(fill="x", padx=30, pady=(18, 6))
        left = ttk.Frame(header, style="TFrame")
        left.pack(side="left")
        self.header_title = ttk.Label(left, text="Dashboard", style="Title.TLabel")
        self.header_title.pack(anchor="w")
        self.header_subtitle = ttk.Label(left, text="", style="Subtitle.TLabel")
        self.header_subtitle.pack(anchor="w", pady=(2, 0))
        switcher = ttk.Frame(header, style="Header.TFrame")
        switcher.pack(side="right", padx=(0, 12))
        ttk.Label(switcher, text="Active Page:", style="MutedBg.TLabel").pack(side="left", padx=(0, 6))
        self.page_switch_var = tk.StringVar()
        self.page_switch = ttk.Combobox(switcher, textvariable=self.page_switch_var,
                                        state="readonly", width=26)
        self.page_switch.pack(side="left")
        self.page_switch.bind("<<ComboboxSelected>>", self._page_switch_selected)
        self._switch_map: dict[str, str] = {}

        self.header_badge = theme.pill(header, "NOT CONNECTED")
        self.header_badge.pack(side="right")

        self.content = ttk.Frame(main, style="TFrame", padding=(30, 6, 30, 10))
        self.content.pack(fill="both", expand=True)
        self.content.columnconfigure(0, weight=1)
        self.content.rowconfigure(0, weight=1)
        for key, _, _ in PAGES:
            frame = ttk.Frame(self.content, style="TFrame")
            frame.grid(row=0, column=0, sticky="nsew")
            self.page_frames[key] = frame

        self._build_dashboard()
        self._build_connect()
        self._build_content_yaml()
        self._build_approve()
        self._build_schedule()
        self._build_reels()
        self._build_insights()
        self._build_library()
        self._build_tools()
        self._build_settings()
        self._build_logs()

        statusbar = ttk.Frame(main, style="TFrame")
        statusbar.pack(fill="x", padx=30, pady=(0, 12))
        self.status_label = ttk.Label(statusbar, text="Ready.", style="MutedBg.TLabel")
        self.status_label.pack(side="left")
        self.progress = ttk.Progressbar(statusbar, mode="indeterminate", length=170)
        self.progress.pack(side="right")

    def select_page(self, key: str) -> None:
        if key not in self.page_frames:
            key = "dashboard"
        self.current_page = key
        title, subtitle, _ = next(p for p in PAGES if p[0] == key)
        self.header_title.config(text=title)
        self.header_subtitle.config(text=subtitle)
        for k, btn in self.nav_buttons.items():
            btn.set_active(k == key)
        self.page_frames[key].tkraise()
        actions = {
            "dashboard": self.refresh_status,
            "connect": self.load_connect_fields,
            "yaml": self.load_content_yaml,
            "schedule": self.load_scheduled,
            "insights": self.refresh_insights,
            "library": self.load_library,
            "tools": self.refresh_tools,
            "settings": self.load_settings,
            "logs": self.refresh_logs,
            "reels": self.load_voice_settings,
        }
        if key in actions:
            try:
                actions[key]()
            except Exception as e:  # noqa: BLE001
                self.notify(str(e), "error")
        self._sync_timers()

    # ------------------------------------------------------------------ #
    # Battery-friendly background timers (no idle polling)
    # ------------------------------------------------------------------ #
    def _on_visibility(self, shown: bool) -> None:
        self._window_visible = shown
        self._sync_timers()

    def _sync_timers(self) -> None:
        visible = self._window_visible and self.state() != "iconic"
        want_logs = self.current_page == "logs" and visible
        if want_logs and self._log_timer is None:
            self._log_timer = self.after(3000, self._poll_logs)
        elif not want_logs and self._log_timer is not None:
            self.after_cancel(self._log_timer)
            self._log_timer = None

        autopilot_on = bool(getattr(self, "autopilot_var", None)
                            and self.autopilot_var.get())
        paused = self.battery_saver.get() and not visible
        want_autopilot = autopilot_on and not paused
        if want_autopilot and self._autopilot_timer is None:
            self._autopilot_timer = self.after(self._autopilot_interval_ms,
                                               self._autopilot_tick)
        elif not want_autopilot and self._autopilot_timer is not None:
            self.after_cancel(self._autopilot_timer)
            self._autopilot_timer = None

    def _poll_logs(self) -> None:
        self._log_timer = None
        if self.current_page == "logs" and self._window_visible and self.state() != "iconic":
            self.refresh_logs()
            self._log_timer = self.after(3000, self._poll_logs)

    def notify(self, text: str, kind: str = "info", toast: bool = True) -> None:
        self.status_label.config(text=text)
        colors = {"info": theme.MUTED, "ok": theme.SUCCESS, "error": theme.DANGER,
                  "warn": theme.WARNING}
        self.status_label.config(foreground=colors.get(kind, theme.MUTED))
        if self._status_after:
            self.after_cancel(self._status_after)
        self._status_after = self.after(9000, lambda: self.status_label.config(
            text="Ready.", foreground=theme.MUTED))
        if toast and kind in ("ok", "warn"):
            theme.Toast(self, text, kind).place(relx=1.0, rely=1.0, x=-24, y=-54, anchor="se")

    def toast(self, text: str, kind: str = "ok") -> None:
        self.notify(text, kind, toast=True)

    def run_job(self, fn, on_done, busy_text: str = "Working...", *, error_dialog: bool = True) -> None:
        def start():
            self.progress.start(12)
            self.notify(busy_text, "info", toast=False)

        def done(result):
            self.progress.stop()
            on_done(result)

        def failed(exc):
            self.progress.stop()
            msg = str(exc)
            self.notify(msg[:180], "error", toast=False)
            if error_dialog:
                messagebox.showerror("FB AutoPost", msg, parent=self)

        self.runner.submit(fn, start, done, failed)

    @staticmethod
    def _field(parent: ttk.Frame, label: str, var: tk.StringVar,
               show: str | None = None, width: int = 46) -> ttk.Entry:
        _, entry = theme.field(parent, label, show=show, width=width)
        entry.config(textvariable=var)
        return entry

    @staticmethod
    def _combo(parent: ttk.Frame, label: str, var: tk.StringVar,
               values: list[str], width: int = 24) -> ttk.Combobox:
        _, box = theme.combo(parent, label, values, width=width)
        box.config(textvariable=var)
        return box

    @staticmethod
    def _make_tree(parent, columns, headings, widths, height=10):
        if isinstance(headings, str):
            headings = [h.strip() for h in headings.split(",")]
        tree = ttk.Treeview(parent, columns=columns, show="headings", height=height)
        for col, head, width in zip(columns, headings, widths):
            tree.heading(col, text=head)
            tree.column(col, width=width, anchor="w", stretch=(col == columns[-1]))
        scroll = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True, pady=(8, 0))
        scroll.pack(side="right", fill="y", pady=(8, 0))
        return tree

    @staticmethod
    def _fill_tree(tree, rows) -> None:
        for item in tree.get_children():
            tree.delete(item)
        for row in rows:
            tree.insert("", "end", values=tuple(str(x) for x in row))

    @staticmethod
    def _open_path(path: Path) -> None:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)

    def open_data_folder(self) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self._open_path(root)

    def open_output_folder(self) -> None:
        base = pages.site_dir(pages.active_slug()) if pages.active_slug() else root
        path = base / "output"
        path.mkdir(parents=True, exist_ok=True)
        self._open_path(path)

    def open_guide(self) -> None:
        guide = bridge.bundle_dir() / "DESKTOP_APP.md"
        if guide.is_file():
            self._open_path(guide)
        else:
            self.notify("Guide not bundled in this build.", "warn")

    def show_about(self) -> None:
        messagebox.showinfo(
            "About FB AutoPost",
            f"FB AutoPost Studio v{VERSION}\n\n"
            "Professional Facebook Page automation through the official Meta Graph API.\n"
            "Each connected Page has its own config.yaml + .env under sites/<Page>/\n"
            "Data folder: " + str(root), parent=self)

    # ------------------------------------------------------------------ #
    # Dashboard
    # ------------------------------------------------------------------ #
    def _build_dashboard(self) -> None:
        frame = self.page_frames["dashboard"]
        outer, body = theme.card(frame, None, None, pad=0)
        hero = ttk.Frame(outer, style="Hero.TFrame", padding=(18, 14))
        hero.pack(fill="x")
        self.hero_title = ttk.Label(hero, text="Welcome to FB AutoPost Studio", style="Hero.TLabel")
        self.hero_title.pack(anchor="w")
        self.hero_sub = ttk.Label(hero, text="Connect your Page, define your content plan in config.yaml, and let automation run.",
                                  style="HeroSub.TLabel")
        self.hero_sub.pack(anchor="w", pady=(3, 0))
        hero_btn = ttk.Button(hero, text="Generate Draft  (Ctrl+G)", style="Accent.TButton",
                              command=self.generate_clicked)
        hero_btn.pack(side="right")

        self.kpis = theme.kpi_row(frame)
        self.kpi_tiles = [
            theme.kpi_tile(self.kpis, "PUBLISHED", "—", theme.SUCCESS),
            theme.kpi_tile(self.kpis, "SCHEDULED", "—", theme.ACCENT),
            theme.kpi_tile(self.kpis, "DRAFTS", "—", theme.WARNING),
            theme.kpi_tile(self.kpis, "FAILED", "—", theme.DANGER),
            theme.kpi_tile(self.kpis, "TOTAL", "—", theme.MUTED),
        ]

        outer, body = theme.card(frame, "Connection & Token Health")
        self.dash_connection = ttk.Label(body, text="Loading...", style="Card.TLabel",
                                         wraplength=900, justify="left")
        self.dash_connection.pack(anchor="w")
        self.dash_health = ttk.Label(body, text="", style="Muted.TLabel")
        self.dash_health.pack(anchor="w", pady=(6, 0))
        row = theme.button_row(body)
        ttk.Button(row, text="Verify Token", command=self.verify_from_dashboard).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Open Facebook Connect",
                   command=lambda: self.select_page("connect")).pack(side="left", padx=8)
        ttk.Button(row, text="Open Content YAML",
                   command=lambda: self.select_page("yaml")).pack(side="left", padx=8)

        outer, body = theme.card(frame, "Setup Checklist",
                                 "Follow these steps once. Green means ready.")
        self.check_fb = ttk.Label(body, text="• Facebook Page: checking...", style="Card.TLabel")
        self.check_fb.pack(anchor="w", pady=2)
        self.check_ai = ttk.Label(body, text="• AI key: checking...", style="Card.TLabel")
        self.check_ai.pack(anchor="w", pady=2)
        self.check_yaml = ttk.Label(body, text="• Content plan (YAML): checking...", style="Card.TLabel")
        self.check_yaml.pack(anchor="w", pady=2)
        self.check_mode = ttk.Label(body, text="• Publish mode: checking...", style="Card.TLabel")
        self.check_mode.pack(anchor="w", pady=2)

        outer, body = theme.card(frame, "Recent Posts")
        self.dash_tree = self._make_tree(body, ("id", "date", "status", "topic"),
                                         ("ID", "Date", "Status", "Topic"),
                                         (55, 110, 145, 590), height=7)

        outer, body = theme.card(frame, "Quick Actions")
        row = theme.button_row(body)
        ttk.Button(row, text="Auto-Schedule Next 3 Days", style="Accent.TButton",
                   command=lambda: self.quick_schedule(3)).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Generate Draft", style="Ghost.TButton",
                   command=self.generate_clicked).pack(side="left", padx=8)
        ttk.Button(row, text="Open Post Library",
                   command=lambda: self.select_page("library")).pack(side="left", padx=8)
        ttk.Button(row, text="Open Insights",
                   command=lambda: self.select_page("insights")).pack(side="left", padx=8)
        ttk.Button(row, text="Backup Data",
                   command=self.backup_now).pack(side="left", padx=8)
        ttk.Button(row, text="Open Output Folder",
                   command=self.open_output_folder).pack(side="left", padx=8)

    def verify_from_dashboard(self) -> None:
        c = load_credentials()
        if not (c["FB_APP_ID"] and c["FB_APP_SECRET"] and c["FB_PAGE_TOKEN"]):
            self.notify("Connect your Facebook Page first.", "warn")
            self.select_page("connect")
            return
        self.run_job(
            lambda: bridge.connect_facebook(
                c["FB_APP_ID"], c["FB_APP_SECRET"], c["FB_PAGE_TOKEN"],
                c["FB_PAGE_ID"], c["FB_GRAPH_VERSION"] or "v23.0", save=False),
            lambda r: (
                self.notify(r["message"], "ok" if r["ok"] else "error"),
                self._update_connection_badge(r["ok"]),
                self._set_token_debug(r.get("debug", {})),
                self.dash_connection.config(
                    text=(f"Connected: {r.get('page_name') or r.get('page_id') or 'Page'}\n"
                          f"Token type: {r.get('token_type', '?')}   •   "
                          f"Expires: {r.get('expires_at') or 'never'}\n"
                          f"Scopes: {', '.join(r.get('scopes', []))}\n"
                          f"Token: {r.get('page_token_preview', '')}")
                    if r["ok"] else r["message"],
                    style="Success.TLabel" if r["ok"] else "Danger.TLabel"),
            ),
            "Verifying Facebook token...",
        )

    def _set_token_debug(self, debug: dict) -> None:
        self._last_token_debug = debug or {}
        health = analytics.token_health(self._last_token_debug)
        self.dash_health.config(text=f"Token health: {health['label']} — {health['detail']}",
                                style="Success.TLabel" if health["ok"] else "Warning.TLabel")

    def refresh_status(self) -> None:
        try:
            s = bridge.status()
        except Exception as e:  # noqa: BLE001
            self.notify(f"Status error: {e}", "error")
            return
        connected = s["connected"]
        self.conn_indicator.config(
            text="●  Connected" if connected else "●  Not connected",
            fg=theme.SUCCESS if connected else theme.DANGER)
        self.header_badge.config(
            text=(f"● CONNECTED • {s['page_name']}" if connected else "○ NOT CONNECTED"),
            bg=theme.SUCCESS_SOFT if connected else theme.SURFACE_ALT,
            fg=theme.SUCCESS if connected else theme.MUTED)
        self.hero_title.config(text=f"Welcome back, {s['page_name']}" if connected
                               else "Welcome to FB AutoPost Studio")
        self.hero_sub.config(text=f"{s['llm_provider'].upper()} content engine  •  "
                                  f"{len(s['post_times'])} posts/day at {', '.join(s['post_times'])}  •  "
                                  f"Voice Reels {'ON' if s['reels_enabled'] else 'OFF'}")
        self.dash_connection.config(
            text=(f"App ID: {s['app_id']}\nPage ID: {s['page_id'] or '(auto-detect)'}\n"
                  f"Page Token: {'configured  ' + mask(load_credentials()['FB_PAGE_TOKEN']) if s['page_token'] else 'not set'}")
            if connected else
            "Not connected yet. Open 'Facebook Connect' and paste your App ID, App Secret and Page Token.",
            style="Success.TLabel" if connected else "Warning.TLabel")

        try:
            creds = load_credentials()
            ai_ok = any([creds.get('GEMINI_API_KEY'), creds.get('OPENAI_API_KEY'),
                         creds.get('ANTHROPIC_API_KEY'), s['llm_provider'] == 'ollama'])
            yaml_ok = pages.config_path().is_file()
            mode = 'Manual approval (safe)' if getattr(bridge.load(), 'require_approval', True) else 'Auto-publish (no approval)'
            self.check_fb.config(text=("✅ Facebook Page: connected" if connected else "⚠️ Facebook Page: not connected (open Facebook Connect)"),
                                 style="Success.TLabel" if connected else "Warning.TLabel")
            self.check_ai.config(text=("✅ AI key: ready" if ai_ok else "⚠️ AI key: missing (open Settings)"),
                                 style="Success.TLabel" if ai_ok else "Warning.TLabel")
            self.check_yaml.config(text=("✅ Content plan (YAML): found" if yaml_ok else "⚠️ Content plan (YAML): missing (open Content YAML)"),
                                   style="Success.TLabel" if yaml_ok else "Warning.TLabel")
            self.check_mode.config(text=f"ℹ️ Publish mode: {mode}", style="Card.TLabel")
        except Exception:
            pass

        rows = s["posts"]
        stats = analytics.post_stats(rows)
        for tile, key in zip(self.kpi_tiles, ("published", "scheduled", "draft", "failed", "total")):
            labels = [w for w in tile.winfo_children() if isinstance(w, ttk.Label)]
            if len(labels) >= 2:
                labels[-1].config(text=str(stats[key]))
        self._fill_tree(self.dash_tree, [
            (r["id"], r["post_date"], r["status"], r["topic"]) for r in rows[:30]
        ])

    def _update_connection_badge(self, ok: bool) -> None:
        self.conn_indicator.config(text="●  Connected" if ok else "●  Not connected",
                                   fg=theme.SUCCESS if ok else theme.DANGER)
        self.header_badge.config(text="● CONNECTED" if ok else "○ NOT CONNECTED",
                                 bg=theme.SUCCESS_SOFT if ok else theme.SURFACE_ALT,
                                 fg=theme.SUCCESS if ok else theme.MUTED)

    # ------------------------------------------------------------------ #
    # Facebook Connect
    # ------------------------------------------------------------------ #
    def _build_connect(self) -> None:
        frame = self.page_frames["connect"]
        outer, body = theme.card(
            frame, "Your Connected Pages — One config.yaml per Page",
            "Each connected Page gets its own config.yaml, .env, database, and output folder.")
        self.pages_tree = self._make_tree(
            body, ("slug", "name", "page_id", "yaml"),
            ("Profile", "Page Name", "Page ID", "Own config.yaml"),
            (140, 180, 120, 440), height=5)
        row = theme.button_row(body)
        ttk.Button(row, text="Use Selected Page", style="Accent.TButton",
                   command=self._switch_from_tree).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Open Its config.yaml",
                   command=self._open_selected_page_yaml).pack(side="left", padx=8)
        ttk.Button(row, text="Open Page Folder",
                   command=self._open_selected_page_folder).pack(side="left", padx=8)
        ttk.Button(row, text="Remove Page", style="Danger.TButton",
                   command=self._delete_selected_page).pack(side="left", padx=8)
        self.pages_hint = ttk.Label(body, text="", style="Muted.TLabel",
                                    wraplength=880, justify="left")
        self.pages_hint.pack(anchor="w", pady=(8, 0))

        outer, body = theme.card(frame, "Connect Your Facebook Page",
                                 "Official Meta Graph API — no password, no browser automation.")
        self.app_id_var = tk.StringVar()
        self.app_secret_var = tk.StringVar()
        self.token_var = tk.StringVar()
        self.page_id_var = tk.StringVar()
        self.graph_var = tk.StringVar(value="v23.0")
        self._field(body, "App ID", self.app_id_var)
        self._secret_entries = [
            self._field(body, "App Secret (Client Secret)", self.app_secret_var, show="•"),
            self._field(body, "Page Access Token", self.token_var, show="•"),
        ]
        self._field(body, "Page ID (optional)", self.page_id_var)
        self._field(body, "Graph API Version", self.graph_var)
        row = theme.button_row(body)
        ttk.Button(row, text="Connect & Verify Page", style="Accent.TButton",
                   command=self.connect_clicked).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Show / Hide Secrets",
                   command=self.toggle_secret_visibility).pack(side="left", padx=8)
        ttk.Button(row, text="Exchange Short Token",
                   command=self.exchange_short_clicked).pack(side="left", padx=8)
        row2 = theme.button_row(body)
        ttk.Button(row2, text="Open Graph API Explorer",
                   command=lambda: webbrowser.open("https://developers.facebook.com/tools/explorer/")).pack(side="left", padx=(0, 8))
        ttk.Button(row2, text="Open Meta for Developers",
                   command=lambda: webbrowser.open("https://developers.facebook.com/apps/")).pack(side="left", padx=8)
        self.connect_result = ttk.Label(body, text="", style="Muted.TLabel",
                                        wraplength=860, justify="left")
        self.connect_result.pack(anchor="w", pady=(12, 0))

        outer, body = theme.card(frame, "How to get these values (3 steps)")
        ttk.Label(body, text=(
            "1. Meta for Developers (developers.facebook.com) → create/select an App → copy App ID and App Secret (Client Secret).\n"
            "2. Graph API Explorer → select your App → Get User Access Token with pages_show_list, pages_read_engagement, pages_manage_posts.\n"
            "3. Paste your Page Access Token and click 'Connect & Verify Page'. Short token? Use 'Exchange Short Token' first.\n"
            "Tip: App Mode can stay 'Development' if you are the Page admin. Credentials are saved locally in .env (chmod 600)."
        ), style="Card.TLabel", wraplength=880, justify="left").pack(anchor="w")

    def load_connect_fields(self) -> None:
        c = load_credentials()
        self.app_id_var.set(c["FB_APP_ID"])
        self.app_secret_var.set(c["FB_APP_SECRET"])
        self.token_var.set(c["FB_PAGE_TOKEN"])
        self.page_id_var.set(c["FB_PAGE_ID"])
        self.graph_var.set(c["FB_GRAPH_VERSION"] or "v23.0")
        self._refresh_page_switch()
        self._refresh_pages()

    def _refresh_page_switch(self) -> None:
        entries = [("Default (root config)", "")]
        for p in pages.list_pages():
            label = (f"{p['page_name']}  [{p['slug']}]"
                     if p.get("page_name") != p["slug"] else p["slug"])
            entries.append((label, p["slug"]))
        self._switch_map = {label: slug for label, slug in entries}
        self.page_switch["values"] = list(self._switch_map)
        slug = pages.active_slug()
        current = next((label for label, s in entries if s == slug), entries[0][0])
        self.page_switch_var.set(current)

    def _refresh_pages(self) -> None:
        items = pages.list_pages()
        self._fill_tree(self.pages_tree, [
            (p["slug"], p["page_name"], p["page_id"], p["yaml_path"]) for p in items
        ])
        active = pages.active_slug()
        self.pages_hint.config(
            text=(f"Active Page: {active or 'Default (root config)'}  •  "
                  f"YAML: {pages.config_path()}\n"
                  "Connect a new Page below to automatically create its own separate config.yaml. "
                  "Reconnecting an existing Page refreshes its token without losing its YAML.")
        )

    def _selected_page_slug(self) -> str:
        sel = self.pages_tree.selection()
        if not sel:
            self.notify("Select a Page from the list first.", "warn")
            return ""
        return str(self.pages_tree.item(sel[0], "values")[0])

    def _page_switch_selected(self, _event=None) -> None:
        self.switch_page(self._switch_map.get(self.page_switch_var.get(), ""))

    def _switch_from_tree(self) -> None:
        slug = self._selected_page_slug()
        if slug:
            self.switch_page(slug)

    def switch_page(self, slug: str | None) -> None:
        try:
            pages.set_active(slug)
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not switch Page: {e}", "error")
            self._refresh_page_switch()
            return
        self._save_ui_state()
        self._refresh_page_switch()
        self._refresh_pages()
        self.load_connect_fields()
        self.load_content_yaml()
        self.load_settings()
        self.refresh_status()
        name = pages.active_slug() or "Default (root config)"
        self.notify(f"Active Page: {name} — editing {pages.config_path()}", "ok")

    def _open_selected_page_yaml(self) -> None:
        slug = self._selected_page_slug()
        if not slug:
            return
        path = pages.site_dir(slug) / "config.yaml"
        if path.is_file():
            self._open_path(path)
        else:
            self.notify("This profile has no config.yaml yet.", "warn")

    def _open_selected_page_folder(self) -> None:
        slug = self._selected_page_slug()
        if not slug:
            return
        folder = pages.site_dir(slug)
        folder.mkdir(parents=True, exist_ok=True)
        self._open_path(folder)

    def _delete_selected_page(self) -> None:
        slug = self._selected_page_slug()
        if not slug:
            return
        if not messagebox.askyesno(
            "Remove Page Profile",
            f"Remove Page '{slug}' and its config.yaml, .env, posts.db and output?\n"
            "Take a Backup first if you may need it later.", parent=self,
        ):
            return
        try:
            pages.delete_page(slug)
            self._save_ui_state()
            self._refresh_page_switch()
            self.load_connect_fields()
            self.load_content_yaml()
            self.load_settings()
            self.refresh_status()
            self.notify(f"Removed Page profile: {slug}.", "ok")
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not remove Page: {e}", "error")

    def toggle_secret_visibility(self) -> None:
        self._secret_shown = not getattr(self, "_secret_shown", False)
        show = "" if self._secret_shown else "•"
        for entry in getattr(self, "_secret_entries", []):
            entry.config(show=show)

    def connect_clicked(self) -> None:
        app_id = self.app_id_var.get().strip()
        secret = self.app_secret_var.get().strip()
        token = self.token_var.get().strip()
        page_id = self.page_id_var.get().strip()
        version = self.graph_var.get().strip() or "v23.0"
        if not (app_id and secret and token):
            self.notify("App ID, App Secret and Page Token are required.", "warn")
            return

        def on_done(r):
            self._update_connection_badge(r["ok"])
            self._set_token_debug(r.get("debug", {}))
            self.connect_result.config(text=r["message"],
                                       style="Success.TLabel" if r["ok"] else "Danger.TLabel")
            self.notify(r["message"], "ok" if r["ok"] else "error")
            if r["ok"]:
                self.page_id_var.set(r.get("page_id") or page_id)
                self.load_connect_fields()
                self.load_content_yaml()
                self.load_settings()
                self.refresh_status()
                self.notify(f"Page ready! Its own config.yaml: {pages.config_path()}", "ok")

        self.run_job(
            lambda: bridge.connect_facebook(app_id, secret, token, page_id, version, save=True),
            on_done, "Verifying with Meta Graph API...",
        )

    def exchange_short_clicked(self) -> None:
        app_id = self.app_id_var.get().strip()
        secret = self.app_secret_var.get().strip()
        short = simpledialog.askstring("Exchange Short-Lived Token",
                                       "Paste your short-lived USER token from Graph API Explorer:",
                                       show="*", parent=self)
        if not short:
            return
        version = self.graph_var.get().strip() or "v23.0"

        def work():
            from .credentials import exchange_short_token

            long_token, pages = exchange_short_token(app_id, secret, short.strip(), version)
            chosen_id = str(pages[0].get("id") or "") if pages else ""
            bridge.save_credentials(app_id, secret, long_token, chosen_id, version)
            return {"token": long_token, "pages": pages}

        def on_done(r):
            self.load_connect_fields()
            msg = f"Long-lived token saved ({len(r['pages'])} Page(s) found). Now click 'Connect & Verify Page'."
            self.connect_result.config(text=msg, style="Success.TLabel")
            self.notify(msg, "ok")

        self.run_job(work, on_done, "Exchanging token with Facebook...")

    # ------------------------------------------------------------------ #
    # Content YAML
    # ------------------------------------------------------------------ #
    def _build_content_yaml(self) -> None:
        from . import yaml_config

        frame = self.page_frames["yaml"]
        self.yaml_page_var = tk.StringVar()
        self.yaml_url_var = tk.StringVar()
        self.yaml_tagline_var = tk.StringVar()
        self.yaml_watermark_var = tk.StringVar()
        self.yaml_niche_var = tk.StringVar()
        self.yaml_audience_var = tk.StringVar()
        self.yaml_language_var = tk.StringVar()
        self.yaml_pillars_var = tk.StringVar()
        self.yaml_times_var = tk.StringVar()
        self.yaml_tz_var = tk.StringVar()
        self.yaml_max_var = tk.StringVar()
        self.yaml_mode_var = tk.StringVar(value="scheduled")
        self.yaml_auto_publish_var = tk.BooleanVar(value=False)
        self.yaml_reels_var = tk.BooleanVar(value=True)
        self.yaml_reels_mode_var = tk.StringVar(value="reel_only")
        self.yaml_voice_var = tk.StringVar()
        self.yaml_weekly_vars: dict[str, tuple[tk.StringVar, tk.StringVar]] = {
            d: (tk.StringVar(), tk.StringVar()) for d in yaml_config.WEEKDAYS
        }

        outer, body = theme.card(frame, "1. Which Facebook Page & Brand",
                                 "Saved in config.yaml — controls the Page identity shown on every card and post.")
        self._field(body, "Page / Brand name", self.yaml_page_var)
        self._field(body, "Facebook Page URL", self.yaml_url_var)
        self._field(body, "Tagline", self.yaml_tagline_var)
        self._field(body, "Watermark text", self.yaml_watermark_var)
        self._field(body, "Niche", self.yaml_niche_var)
        self._field(body, "Target audience (comma separated)", self.yaml_audience_var)
        self._field(body, "Content language", self.yaml_language_var)

        outer, body = theme.card(frame, "2. What Content to Auto-Create",
                                 "Content pillars + day-by-day weekly calendar drive the AI generator.")
        self._field(body, "Content pillars (comma separated)", self.yaml_pillars_var)
        self.yaml_formats_info = ttk.Label(body, text="", style="Muted.TLabel",
                                           wraplength=880, justify="left")
        self.yaml_formats_info.pack(anchor="w", pady=(6, 10))
        week_grid = ttk.Frame(body, style="Card.TFrame")
        week_grid.pack(fill="x")
        for idx, day in enumerate(yaml_config.WEEKDAYS):
            row = ttk.Frame(week_grid, style="Card.TFrame")
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=day.title(), style="Card.TLabel", width=13, anchor="w").pack(side="left")
            topic_var, fmt_var = self.yaml_weekly_vars[day]
            ttk.Entry(row, textvariable=topic_var, width=30).pack(side="left", padx=(0, 8))
            ttk.Entry(row, textvariable=fmt_var, width=24).pack(side="left")
            if idx == 0:
                ttk.Label(row, text="Topic / Pillar", style="Muted.TLabel").pack(side="left", padx=(10, 0))
                ttk.Label(row, text="Format", style="Muted.TLabel").pack(side="left", padx=(8, 0))

        outer, body = theme.card(frame, "3. Auto-Publish & Schedule",
                                 "Post times and timezone come from config.yaml; approval from .env.")
        self._field(body, "Daily post times (HH:MM, ...)", self.yaml_times_var)
        self._field(body, "Max posts per day", self.yaml_max_var)
        self._field(body, "Timezone", self.yaml_tz_var)
        self._combo(body, "Publish mode", self.yaml_mode_var, ["scheduled", "immediate"])
        ttk.Checkbutton(body, text="Auto-publish WITHOUT my approval (fully automatic) — NOT recommended for beginners",
                        variable=self.yaml_auto_publish_var).pack(anchor="w", pady=(6, 2))
        ttk.Label(body, text="Recommended: keep approval ON until you trust the generated posts.",
                  style="Muted.TLabel", wraplength=860, justify="left").pack(anchor="w", pady=(0, 4))
        ttk.Checkbutton(body, text="Auto-create voice-over Reels with posts",
                        variable=self.yaml_reels_var).pack(anchor="w", pady=2)
        self._combo(body, "Reels mode", self.yaml_reels_mode_var, ["reel_only", "both"])
        self._field(body, "Voice style", self.yaml_voice_var)
        row = theme.button_row(body)
        ttk.Button(row, text="Save Page, Content & Schedule Settings", style="Accent.TButton",
                   command=self.save_content_yaml).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Auto-Generate & Schedule Next 3 Days", style="Success.TButton",
                   command=self.auto_schedule_from_yaml).pack(side="left", padx=8)

        outer, body = theme.card(frame, "4. config.yaml — Full Raw Editor",
                                 "Edit every advanced option (formats, hooks, captions, quiz, overlay, reels).",
                                 expand=True)
        self.yaml_file_label = ttk.Label(body, text="", style="Muted.TLabel")
        self.yaml_file_label.pack(anchor="w")
        self.yaml_raw = tk.Text(body, height=14, bg="#0A0F15", fg="#B7C6D6",
                                insertbackground=theme.TEXT, relief="flat",
                                borderwidth=8, font=(theme.MONO, 10), wrap="none")
        self.yaml_raw.pack(fill="both", expand=True, pady=(8, 8))
        row = theme.button_row(body)
        ttk.Button(row, text="Apply Raw YAML", style="Accent.TButton",
                   command=self.apply_raw_yaml).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Reload from Disk",
                   command=self.load_content_yaml).pack(side="left", padx=8)
        ttk.Button(row, text="Restore Bundled Default",
                   command=self.restore_default_yaml).pack(side="left", padx=8)
        ttk.Button(row, text="Open in Text Editor",
                   command=self.open_yaml_in_editor).pack(side="left", padx=8)
        ttk.Button(row, text="Open Data Folder",
                   command=self.open_data_folder).pack(side="left", padx=8)

    def load_content_yaml(self) -> None:
        from . import yaml_config

        try:
            s = yaml_config.summary()
            raw_text = pages.config_path().read_text(encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not read config.yaml: {e}", "error")
            return
        self.yaml_file_label.config(text=f"Active file: {s['path']}")
        self.yaml_page_var.set(s["page_name"])
        self.yaml_url_var.set(s["page_url"])
        self.yaml_tagline_var.set(s["tagline"])
        self.yaml_watermark_var.set(s["watermark"])
        self.yaml_niche_var.set(s["niche"])
        self.yaml_audience_var.set(yaml_config.as_lines(s["audience"]))
        self.yaml_language_var.set(s["language"])
        self.yaml_pillars_var.set(yaml_config.as_lines(s["pillars"]))
        self.yaml_times_var.set(", ".join(s["post_times"]))
        self.yaml_tz_var.set(s["timezone"])
        self.yaml_max_var.set(str(s["max_posts_per_day"]))
        self.yaml_mode_var.set(s["publish_mode"] if s["publish_mode"] in ("scheduled", "immediate") else "scheduled")
        self.yaml_auto_publish_var.set(not s["require_approval"])
        self.yaml_reels_var.set(bool(s["reels_enabled"]))
        self.yaml_reels_mode_var.set(s["reels_mode"] if s["reels_mode"] in ("reel_only", "both") else "reel_only")
        self.yaml_voice_var.set(s["voice_style"])
        self.yaml_formats_info.config(
            text=f"Available formats ({len(s['formats'])}): " + ", ".join(s["formats"]) +
                 f"   |   Hashtags per post: {s['hashtags_count']}")
        for day, (topic_var, fmt_var) in self.yaml_weekly_vars.items():
            plan = (s["weekly_plan"] or {}).get(day) or {}
            topic_var.set(plan.get("topic") or plan.get("pillar") or "")
            fmt_var.set(plan.get("format") or "")
        self.yaml_raw.delete("1.0", "end")
        self.yaml_raw.insert("1.0", raw_text)

    def save_content_yaml(self) -> None:
        from . import yaml_config

        weekly = {day: (t.get().strip(), f.get().strip())
                  for day, (t, f) in self.yaml_weekly_vars.items()}
        yaml_updates, env_updates = yaml_config.structured_updates(
            self.yaml_page_var.get(), self.yaml_url_var.get(), self.yaml_tagline_var.get(),
            self.yaml_niche_var.get(), self.yaml_pillars_var.get(), self.yaml_audience_var.get(),
            self.yaml_language_var.get(), self.yaml_times_var.get(), self.yaml_tz_var.get(),
            self.yaml_max_var.get(), self.yaml_mode_var.get(), weekly,
            self.yaml_reels_var.get(), self.yaml_reels_mode_var.get(), self.yaml_voice_var.get(),
            self.yaml_auto_publish_var.get(), self.yaml_watermark_var.get(),
        )
        try:
            missing = bridge.patch_yaml(pages.config_path(), yaml_updates)
            bridge.save_env_values(env_updates)
            self.load_content_yaml()
            self.notify(
                "Page, content plan and schedule saved to config.yaml." +
                (f" (keys not in this file: {', '.join(missing)})" if missing else ""), "ok")
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not save config.yaml: {e}", "error")

    def apply_raw_yaml(self) -> None:
        from . import yaml_config

        ok, msg = yaml_config.save_yaml_text(pages.config_path(), self.yaml_raw.get("1.0", "end"))
        self.notify(msg, "ok" if ok else "error")
        if ok:
            self.load_content_yaml()
            self.refresh_status()
        else:
            messagebox.showerror("Invalid config.yaml", msg, parent=self)

    def restore_default_yaml(self) -> None:
        default = bridge.bundle_dir() / "config.yaml"
        if not default.is_file():
            self.notify("Bundled default config.yaml not found.", "warn")
            return
        if not messagebox.askyesno("Restore Default",
                                   "Replace current config.yaml with the bundled default? "
                                   "A backup of your current file will be created.", parent=self):
            return
        from . import yaml_config

        ok, msg = yaml_config.save_yaml_text(pages.config_path(), default.read_text(encoding="utf-8"))
        self.notify(msg, "ok" if ok else "error")
        if ok:
            self.load_content_yaml()
            self.refresh_status()

    def open_yaml_in_editor(self) -> None:
        self._open_path(pages.config_path())

    def auto_schedule_from_yaml(self) -> None:
        self.save_content_yaml()
        self.select_page("schedule")
        self.run_job(
            lambda: bridge.schedule_days(3),
            lambda out: (self.notify("Auto-generated & scheduled next 3 days from config.yaml.", "ok"),
                         messagebox.showinfo("Auto-Schedule Complete", out or "Done.", parent=self),
                         self.load_scheduled(), self.refresh_status()),
            "Auto-creating and scheduling posts from config.yaml...",
        )

    # ------------------------------------------------------------------ #
    # Create & Approve
    # ------------------------------------------------------------------ #
    def _build_approve(self) -> None:
        frame = self.page_frames["approve"]
        outer, body = theme.card(frame, "Step 1 — Generate a Fresh Draft",
                                 "AI writes the topic, caption and branded card image. Nothing is posted automatically.")
        row = theme.button_row(body)
        ttk.Button(row, text="Generate New Draft  (Ctrl+G)", style="Accent.TButton",
                   command=self.generate_clicked).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Load Latest Draft",
                   command=self.load_latest_draft).pack(side="left", padx=8)
        self.draft_info = ttk.Label(body, text="No draft loaded yet.", style="Muted.TLabel")
        self.draft_info.pack(anchor="w", pady=(8, 0))

        outer, body = theme.card(frame, "Step 2 — Review, Edit & Approve", expand=True)
        preview_row = ttk.Frame(body, style="Card.TFrame")
        preview_row.pack(fill="both", expand=True)
        self.preview_label = tk.Label(preview_row, bg=theme.SURFACE_ALT, fg=theme.MUTED,
                                      text="Card preview\n\nwill appear here", width=42, height=20,
                                      font=theme.font(10))
        self.preview_label.pack(side="left", padx=(0, 16))

        right = ttk.Frame(preview_row, style="Card.TFrame")
        right.pack(side="left", fill="both", expand=True)
        ttk.Label(right, text="Caption / Post Text (editable)", style="CardTitle.TLabel").pack(anchor="w")
        self.caption_text = tk.Text(right, height=10, bg=theme.SURFACE_ALT, fg=theme.TEXT,
                                    insertbackground=theme.TEXT, relief="flat",
                                    borderwidth=8, font=theme.font(10), wrap="word")
        self.caption_text.pack(fill="both", expand=True, pady=(6, 8))
        self.first_comment_var = tk.StringVar()
        self._field(right, "First comment", self.first_comment_var, width=54).config(state="readonly")
        self.narration_var = tk.StringVar()
        self._field(right, "Voice narration preview", self.narration_var, width=54).config(state="readonly")

        self.approved_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(body, text="I have reviewed the image and caption — approve this post",
                        variable=self.approved_var, command=self._toggle_approval).pack(
                            anchor="w", pady=(12, 4))
        row = theme.button_row(body)
        self.publish_btn = ttk.Button(row, text="Approve & Publish Now  (Ctrl+Enter)",
                                      style="Accent.TButton", state="disabled",
                                      command=self.publish_now_clicked)
        self.publish_btn.pack(side="left", padx=(0, 8))
        self.schedule_btn = ttk.Button(row, text="Approve & Schedule",
                                       state="disabled", command=self.schedule_draft_clicked)
        self.schedule_btn.pack(side="left", padx=8)
        self.reel_btn = ttk.Button(row, text="Build Voice Reel",
                                   state="disabled", command=self.reel_from_draft_clicked)
        self.reel_btn.pack(side="left", padx=8)
        ttk.Button(row, text="Discard Preview",
                   style="Ghost.TButton", command=self.discard_draft).pack(side="left", padx=8)
        self.approval_hint = ttk.Label(body, text="Step: Generate a draft, review it, then tick approval to enable publishing.",
                                       style="Muted.TLabel", wraplength=860, justify="left")
        self.approval_hint.pack(anchor="w", pady=(8, 0))

    def _toggle_approval(self) -> None:
        state = "normal" if (self.approved_var.get() and self.current_draft) else "disabled"
        self.publish_btn.config(state=state)
        self.schedule_btn.config(state=state)
        self._refresh_approval_hint()

    def _save_caption_edit(self) -> None:
        if not self.current_draft:
            return
        edited = self.caption_text.get("1.0", "end").strip()
        if edited == (self.current_draft.get("caption") or "").strip():
            return
        post_id = self.current_draft["id"]
        self.current_draft["caption"] = edited
        try:
            cfg = bridge.load()
            bridge.db.set_db_path(cfg.database_path)
            bridge.db.update_post(post_id, caption=edited)
            img = self.current_draft.get("image_path")
            if img:
                jf = Path(img).with_name(f"post-{post_id}.json")
                if jf.is_file():
                    data = json.loads(jf.read_text(encoding="utf-8"))
                    data["caption"] = edited
                    jf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.notify(f"Caption edit could not be saved: {e}", "warn")

    def generate_clicked(self) -> None:
        self.approved_var.set(False)
        self._toggle_approval()
        self.run_job(bridge.generate_draft, self._show_draft, "Generating AI post & card image...")

    def load_latest_draft(self) -> None:
        try:
            cfg = bridge.load()
            bridge.db.set_db_path(cfg.database_path)
            rows = bridge.db.list_posts(1)
        except Exception as e:  # noqa: BLE001
            self.notify(str(e), "error")
            return
        if not rows:
            self.notify("No posts in database yet. Generate a draft first.", "warn")
            return
        self._show_draft(dict(rows[0]))

    def _refresh_approval_hint(self) -> None:
        if not hasattr(self, 'approval_hint'):
            return
        if not self.current_draft:
            self.approval_hint.config(text="Step: Generate a draft, review it, then tick approval to enable publishing.")
        elif not self.approved_var.get():
            self.approval_hint.config(text="Step: Review the image/caption, then tick the approval box to enable Publish/Schedule.")
        else:
            self.approval_hint.config(text="Ready: You can Publish Now or Schedule this approved draft.")

    def _show_draft(self, row: dict) -> None:
        self.current_draft = row
        self.approved_var.set(False)
        self.publish_btn.config(state="disabled")
        self.schedule_btn.config(state="disabled")
        self.reel_btn.config(state="normal" if row.get("image_path") else "disabled")
        self._refresh_approval_hint()
        self.draft_info.config(
            text=f"Draft #{row.get('id')}  •  {row.get('post_date', '')}  •  "
                 f"Topic: {row.get('topic', '')}  •  Status: {row.get('status', '')}",
            style="Card.TLabel")
        self.caption_text.delete("1.0", "end")
        self.caption_text.insert("1.0", row.get("caption") or "")
        self.first_comment_var.set((row.get("first_comment") or "")[:200])
        try:
            cfg = bridge.load()
            script = build_voice_script(row, cfg)
            self.narration_var.set(" ".join(script.split())[:220])
        except Exception:
            self.narration_var.set("")
        image = row.get("image_path") or ""
        if image and Path(image).is_file():
            try:
                img = Image.open(image).convert("RGB")
                img.thumbnail((330, 430))
                self._preview_img = ImageTk.PhotoImage(img)
                self.preview_label.config(image=self._preview_img, text="")
            except Exception as e:  # noqa: BLE001
                self.preview_label.config(text=f"Preview error: {e}")
        else:
            self.preview_label.config(image="", text="Image no longer on disk")
        self.notify(f"Draft #{row.get('id')} ready for approval.", "ok")

    def discard_draft(self) -> None:
        self._save_caption_edit()
        self.current_draft = None
        self.approved_var.set(False)
        self._toggle_approval()
        self.reel_btn.config(state="disabled")
        self.preview_label.config(image="", text="Card preview\n\nwill appear here")
        self.caption_text.delete("1.0", "end")
        self.first_comment_var.set("")
        self.narration_var.set("")
        self.draft_info.config(text="No draft loaded yet.", style="Muted.TLabel")
        self._refresh_approval_hint()
        self.notify("Draft cleared from preview (kept in database).")

    def publish_now_clicked(self) -> None:
        if not self.current_draft or self.publish_btn.cget("state") == "disabled":
            return
        self._save_caption_edit()
        post_id = self.current_draft["id"]
        self.run_job(
            lambda: bridge.publish_draft(post_id),
            lambda out: (
                self.notify("Post published successfully.", "ok"),
                self.approved_var.set(False), self._toggle_approval(), self.refresh_status(),
            ),
            "Uploading post to Facebook...",
        )

    def schedule_draft_clicked(self) -> None:
        if not self.current_draft or self.schedule_btn.cget("state") == "disabled":
            return
        self._save_caption_edit()
        post_id = self.current_draft["id"]
        days = simpledialog.askinteger("Schedule Draft", "Schedule for which day?",
                                       initialvalue=1, minvalue=1, maxvalue=30, parent=self)
        if days is None:
            return
        from datetime import timedelta
        from zoneinfo import ZoneInfo

        import main as cli

        cfg = bridge.load()
        hhmm = cfg.posting_times()[0]
        ts = cli.next_post_ts(hhmm, cfg.timezone, day_offset=days - 1)
        when = datetime.fromtimestamp(ts, ZoneInfo(cfg.timezone)).strftime("%Y-%m-%d %H:%M %Z")

        def work():
            return self._schedule_one(post_id, ts)

        self.run_job(
            work,
            lambda out: (
                self.notify(f"Post scheduled for {when}.", "ok"),
                self.approved_var.set(False), self._toggle_approval(), self.refresh_status(),
            ),
            "Scheduling post on Facebook...",
        )

    @staticmethod
    def _schedule_one(post_id: int, ts: int) -> str:
        import main as cli

        cfg = bridge.load(require_token=True)
        bridge.db.set_db_path(cfg.database_path)
        row = bridge.db.get_post(post_id)
        if not row:
            raise RuntimeError(f"Draft #{post_id} not found in database.")
        res = cli.publish_row(cfg, row, schedule_ts=ts)
        return f"Scheduled post id={res['post_id']} ({res['status']})"

    def reel_from_draft_clicked(self) -> None:
        if not self.current_draft:
            return
        self.select_page("reels")
        self.reel_id_var.set(str(self.current_draft["id"]))
        self.show_narration_preview()

    # ------------------------------------------------------------------ #
    # Schedule
    # ------------------------------------------------------------------ #
    def _build_schedule(self) -> None:
        frame = self.page_frames["schedule"]
        outer, body = theme.card(frame, "Facebook-Native Scheduling",
                                 "Posts are uploaded to Facebook ahead of time — your PC does not need to stay on.")
        info = ttk.Frame(body, style="Info.TFrame", padding=(10, 8))
        info.pack(fill="x", pady=(0, 8))
        ttk.Label(info, text="Easy mode: choose days → click 'Schedule Next N Days'. Facebook will publish automatically (PC can be off).",
                  style="Info.TLabel", wraplength=860, justify="left").pack(anchor="w")
        row = theme.button_row(body)
        ttk.Label(row, text="Days ahead:", style="Card.TLabel").pack(side="left")
        self.days_var = tk.StringVar(value="3")
        ttk.Combobox(row, textvariable=self.days_var, values=["1", "2", "3", "5", "7"],
                     width=5, state="readonly").pack(side="left", padx=(6, 14))
        ttk.Button(row, text="Schedule Next N Days (Recommended)", style="Accent.TButton",
                   command=self.schedule_days_clicked).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Schedule Full Week",
                   command=self.schedule_week_clicked).pack(side="left", padx=8)
        ttk.Button(row, text="Refresh List", style="Ghost.TButton",
                   command=self.load_scheduled).pack(side="left", padx=8)

        outer, body = theme.card(frame, "Upcoming Scheduled Posts on Facebook")
        self.sched_tree = self._make_tree(body, ("id", "time", "message"),
                                          ("Post ID", "Publish Time", "Message"),
                                          (150, 190, 570), height=11)
        row = theme.button_row(body)
        ttk.Button(row, text="Delete Selected Scheduled Post", style="Danger.TButton",
                   command=self.delete_scheduled_clicked).pack(side="left")

        outer, body = theme.card(frame, "Auto-Pilot — Hands-Free Refill",
                                 "Checks periodically; when scheduled posts run low, generates fresh ones from config.yaml.")
        self.autopilot_var = tk.BooleanVar(value=False)
        self.autopilot_min_var = tk.StringVar(value="3")
        self.autopilot_every_var = tk.StringVar(value=str(self._autopilot_interval_ms // 60_000))
        ttk.Checkbutton(body, text="Enable Auto-Pilot (auto-create + auto-schedule from config.yaml)",
                        variable=self.autopilot_var, command=self._autopilot_toggle).pack(
                            anchor="w", pady=(0, 6))
        row = ttk.Frame(body, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="Keep at least", style="Card.TLabel").pack(side="left")
        ttk.Combobox(row, textvariable=self.autopilot_min_var,
                     values=["1", "2", "3", "5", "7"], width=4,
                     state="readonly").pack(side="left", padx=(6, 6))
        ttk.Label(row, text="posts • check every", style="Card.TLabel").pack(side="left")
        ttk.Combobox(row, textvariable=self.autopilot_every_var,
                     values=["5", "15", "30", "60"], width=4,
                     state="readonly").pack(side="left", padx=(6, 6))
        ttk.Label(row, text="min", style="Card.TLabel").pack(side="left")
        ttk.Button(row, text="Check Now", command=self.autopilot_tick).pack(side="left", padx=(14, 0))
        ttk.Label(body, text="Tip: Auto-Pilot is optional. If you are new, use manual scheduling first.",
                  style="Muted.TLabel", wraplength=860, justify="left").pack(anchor="w", pady=(6, 0))
        self.autopilot_status = ttk.Label(body, text="", style="Muted.TLabel")
        self.autopilot_status.pack(anchor="w", pady=(8, 0))

    def _apply_autopilot_interval(self) -> None:
        try:
            self._autopilot_interval_ms = max(1, int(self.autopilot_every_var.get())) * 60_000
            self._save_ui_state()
            self._sync_timers()
        except ValueError:
            pass

    def _autopilot_toggle(self) -> None:
        self._save_ui_state()
        self._sync_timers()
        if self.autopilot_var.get():
            self.notify("Auto-Pilot ON — checks only while the app window is active.", "ok")
        else:
            self.notify("Auto-Pilot OFF — no background checks.", "info", toast=False)

    def quick_schedule(self, days: int) -> None:
        self.select_page("schedule")
        self.days_var.set(str(days))
        self.schedule_days_clicked()

    def schedule_days_clicked(self) -> None:
        days = int(self.days_var.get() or 1)
        self.run_job(
            lambda: bridge.schedule_days(days),
            lambda out: (self.notify(f"Scheduled posts for next {days} day(s).", "ok"),
                         self.load_scheduled(), self.refresh_status()),
            f"Generating & scheduling {days} day(s) of posts...",
        )

    def schedule_week_clicked(self) -> None:
        self.run_job(
            bridge.schedule_week,
            lambda out: (self.notify("Weekly schedule complete.", "ok"),
                         self.load_scheduled(), self.refresh_status()),
            "Generating & scheduling 7 posts...",
        )

    def load_scheduled(self) -> None:
        def work():
            try:
                return bridge.facebook_scheduled_posts()
            except Exception:
                return []

        self.run_job(work, self._fill_scheduled, "Loading scheduled posts from Facebook...",
                     error_dialog=False)

    def _fill_scheduled(self, posts: list[dict]) -> None:
        rows = []
        for p in posts:
            ts = int(p.get("scheduled_publish_time") or 0)
            when = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "—"
            msg = " ".join(str(p.get("message") or "").split())[:110]
            rows.append((p.get("id", ""), when, msg))
        self._fill_tree(self.sched_tree, rows)
        self.notify(f"Found {len(rows)} scheduled post(s) on Facebook.", "ok", toast=False)

    def autopilot_tick(self) -> None:
        if not getattr(self, "autopilot_var", None) or not self.autopilot_var.get():
            self.notify("Auto-Pilot is off.", "info", toast=False)
            return
        if self.runner.busy:
            return
        try:
            threshold = max(1, int(self.autopilot_min_var.get() or 3))
            posts = bridge.facebook_scheduled_posts()
            self.autopilot_status.config(
                text=f"Last check: {datetime.now():%H:%M} • {len(posts)} scheduled on Facebook "
                     f"(target ≥ {threshold})", style="Muted.TLabel")
        except Exception as e:  # noqa: BLE001
            self.autopilot_status.config(text=f"Last check failed: {e}", style="Danger.TLabel")
            return
        if len(posts) >= threshold:
            return
        days = min(7, max(1, threshold - len(posts) + 1))
        self.runner.submit(
            lambda: bridge.schedule_days(days),
            lambda out: self.notify(f"Auto-Pilot scheduled {days} day(s) from config.yaml.", "ok"),
            lambda exc: self.notify(f"Auto-Pilot failed: {exc}", "error", toast=False),
        )

    def _autopilot_tick(self) -> None:
        self._autopilot_timer = None
        try:
            visible = self._window_visible and self.state() != "iconic"
            if (self.autopilot_var.get() and not self.runner.busy
                    and not (self.battery_saver.get() and not visible)):
                threshold = max(1, int(self.autopilot_min_var.get() or 3))
                posts = bridge.facebook_scheduled_posts()
                if len(posts) < threshold:
                    days = min(7, max(1, threshold - len(posts) + 1))
                    self.runner.submit(
                        lambda: bridge.schedule_days(days),
                        lambda out: self.notify(f"Auto-Pilot scheduled {days} day(s) from config.yaml.", "ok"),
                        lambda exc: self.notify(f"Auto-Pilot failed: {exc}", "error", toast=False),
                    )
        except Exception:
            pass
        self._sync_timers()

    def delete_scheduled_clicked(self) -> None:
        sel = self.sched_tree.selection()
        if not sel:
            self.notify("Select a scheduled post first.", "warn")
            return
        post_id = self.sched_tree.item(sel[0], "values")[0]
        if not messagebox.askyesno("Delete Scheduled Post",
                                   f"Delete scheduled post {post_id} from Facebook?", parent=self):
            return
        self.run_job(lambda: bridge.delete_scheduled_post(post_id),
                     lambda out: (self.notify(out, "ok"), self.load_scheduled(), self.refresh_status()),
                     "Deleting scheduled post...")

    # ------------------------------------------------------------------ #
    # Voice Reels
    # ------------------------------------------------------------------ #
    def _build_reels(self) -> None:
        frame = self.page_frames["reels"]
        outer, body = theme.card(frame, "Voice-Over Reels (AI Narration)",
                                 "Turns each card into a narrated 9:16 MP4 using Gemini TTS with a local voice fallback.")
        self.reels_enabled_var = tk.BooleanVar(value=True)
        self.reels_mode_var = tk.StringVar(value="reel_only")
        self.reels_provider_var = tk.StringVar(value="gemini")
        self.reels_model_var = tk.StringVar(value="gemini-3.8-flash-tts")
        self.reels_voice_var = tk.StringVar()
        self.reels_audio_var = tk.StringVar()
        ttk.Checkbutton(body, text="Generate a voice-over Reel automatically with every published post",
                        variable=self.reels_enabled_var).pack(anchor="w", pady=(0, 8))
        self._combo(body, "Publish mode", self.reels_mode_var, ["reel_only", "both"])
        self._combo(body, "Voice provider", self.reels_provider_var, ["gemini", "auto", "say"])
        self._field(body, "TTS model", self.reels_model_var)
        self._field(body, "Voice style", self.reels_voice_var)
        self._field(body, "Background audio (optional MP3)", self.reels_audio_var)
        row = theme.button_row(body)
        ttk.Button(row, text="Browse Audio...", command=self.browse_audio).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Save Voice Settings", style="Accent.TButton",
                   command=self.save_voice_settings).pack(side="left", padx=8)
        self.voice_status = ttk.Label(body, text="", style="Muted.TLabel", wraplength=860)
        self.voice_status.pack(anchor="w", pady=(8, 0))

        outer, body = theme.card(frame, "Build or Publish a Reel for a Draft")
        row = theme.button_row(body)
        ttk.Label(row, text="Post ID:", style="Card.TLabel").pack(side="left")
        self.reel_id_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.reel_id_var, width=8).pack(side="left", padx=(6, 14))
        ttk.Button(row, text="Preview Narration Script",
                   command=self.show_narration_preview).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Build MP4 (Preview Only)",
                   command=self.build_reel_clicked).pack(side="left", padx=8)
        ttk.Button(row, text="Build & Publish Reel", style="Accent.TButton",
                   command=self.publish_reel_clicked).pack(side="left", padx=8)
        self.narration_box = tk.Text(body, height=6, bg="#0A0F15", fg="#A9C8F5",
                                     relief="flat", borderwidth=8, font=(theme.MONO, 10), wrap="word")
        self.narration_box.pack(fill="x", pady=(10, 0))

    def load_voice_settings(self) -> None:
        try:
            cfg = bridge.load()
            r = cfg.reels
            self.reels_enabled_var.set(bool(r.enabled))
            self.reels_mode_var.set(r.mode)
            self.reels_provider_var.set(r.tts_provider)
            self.reels_model_var.set(r.tts_model)
            self.reels_voice_var.set(r.voice)
            self.reels_audio_var.set(r.audio_path)
        except Exception as e:  # noqa: BLE001
            self.notify(str(e), "error")

    def browse_audio(self) -> None:
        path = filedialog.askopenfilename(title="Select background audio",
                                          filetypes=[("Audio", "*.mp3 *.wav *.m4a"), ("All", "*.*")],
                                          parent=self)
        if path:
            self.reels_audio_var.set(path)

    def save_voice_settings(self) -> None:
        updates = {
            "reels.enabled": self.reels_enabled_var.get(),
            "reels.mode": self.reels_mode_var.get(),
            "reels.voice.provider": self.reels_provider_var.get(),
            "reels.voice.model": self.reels_model_var.get(),
            "reels.voice.style": self.reels_voice_var.get(),
            "reels.voice.enabled": True,
            "reels.audio.background_music": bool(self.reels_audio_var.get().strip()),
            "reels.audio.background_volume": 0.12 if self.reels_audio_var.get().strip() else 0.0,
        }
        env_updates = {
            "REELS_ENABLED": "true" if self.reels_enabled_var.get() else "false",
            "REELS_AUDIO_PATH": self.reels_audio_var.get().strip(),
        }
        try:
            bridge.save_env_values(env_updates)
            missing = bridge.patch_yaml(pages.config_path(), updates)
            self.voice_status.config(
                text="Voice settings saved." + (f" (not found in config: {', '.join(missing)})" if missing else ""),
                style="Success.TLabel")
            self.notify("Voice settings saved.", "ok")
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not save voice settings: {e}", "error")

    def _reel_post_id(self) -> int | None:
        raw = self.reel_id_var.get().strip() or (
            str(self.current_draft["id"]) if self.current_draft else ""
        )
        if not raw.isdigit():
            self.notify("Enter a numeric Post ID first (or load a draft).", "warn")
            return None
        return int(raw)

    def show_narration_preview(self) -> None:
        from src.reels import load_record

        post_id = self._reel_post_id()
        if post_id is None:
            return
        try:
            cfg = bridge.load()
            bridge.db.set_db_path(cfg.database_path)
            row = bridge.db.get_post(post_id)
            if not row:
                raise RuntimeError(f"Post #{post_id} not found.")
            record = load_record(row)
            script = build_voice_script(record, cfg)
            self.narration_box.delete("1.0", "end")
            self.narration_box.insert("1.0", script)
            self.notify(f"Narration script for post #{post_id} ready.", "ok")
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not build narration preview: {e}", "error")

    def build_reel_clicked(self) -> None:
        post_id = self._reel_post_id()
        if post_id is None:
            return
        self.run_job(lambda: bridge.build_reel(post_id, publish=False),
                     lambda out: self.notify("Voice Reel MP4 built.", "ok"),
                     "Synthesizing voice-over and rendering MP4...")

    def publish_reel_clicked(self) -> None:
        post_id = self._reel_post_id()
        if post_id is None:
            return
        self.run_job(lambda: bridge.build_reel(post_id, publish=True),
                     lambda out: self.notify("Voice Reel published.", "ok"),
                     "Building and uploading Voice Reel to Facebook...")

    # ------------------------------------------------------------------ #
    # Insights
    # ------------------------------------------------------------------ #
    def _build_insights(self) -> None:
        frame = self.page_frames["insights"]
        outer, body = theme.card(frame, "Status Breakdown")
        self.insight_kpis = theme.kpi_row(body)
        self.insight_tiles = [
            theme.kpi_tile(self.insight_kpis, "PUBLISHED", "—", theme.SUCCESS),
            theme.kpi_tile(self.insight_kpis, "SCHEDULED", "—", theme.ACCENT),
            theme.kpi_tile(self.insight_kpis, "DRAFTS", "—", theme.WARNING),
            theme.kpi_tile(self.insight_kpis, "FAILED", "—", theme.DANGER),
            theme.kpi_tile(self.insight_kpis, "SUCCESS RATE", "—", "#A855F7"),
        ]

        outer, body = theme.card(frame, "Last 7 Days Activity", "Posts generated per day (local database).")
        self.chart = tk.Canvas(body, bg=theme.SURFACE, highlightthickness=0, height=190)
        self.chart.pack(fill="x")
        row = theme.button_row(body)
        ttk.Button(row, text="Refresh Insights", style="Ghost.TButton",
                   command=self.refresh_insights).pack(side="left")

        outer, body = theme.card(frame, "Token & Automation Health")
        self.insight_health = ttk.Label(body, text="", style="Card.TLabel", wraplength=860, justify="left")
        self.insight_health.pack(anchor="w")

    def refresh_insights(self) -> None:
        try:
            s = bridge.status()
            rows = s["posts"]
            stats = analytics.post_stats(rows)
            rate = (stats["published"] / max(1, stats["published"] + stats["failed"])) * 100
            values = [stats["published"], stats["scheduled"], stats["draft"],
                      stats["failed"], f"{rate:.0f}%"]
            for tile, val in zip(self.insight_tiles, values):
                labels = [w for w in tile.winfo_children() if isinstance(w, ttk.Label)]
                if len(labels) >= 2:
                    labels[-1].config(text=str(val))
            self._draw_chart(analytics.daily_activity(rows, 7))
            health = analytics.token_health(self._last_token_debug)
            self.insight_health.config(
                text=(f"Token: {health['label']} ({health['detail']})\n"
                      f"Page: {s['page_name']}   •   AI: {s['llm_provider']}   •   "
                      f"Voice Reels: {'ON' if s['reels_enabled'] else 'OFF'}\n"
                      f"Daily schedule: {', '.join(s['post_times'])} ({s['timezone']})\n"
                      "Tip: run 'Auto-Schedule Next 3 Days' to queue posts on Facebook's servers."))
        except Exception as e:  # noqa: BLE001
            self.notify(str(e), "error", toast=False)

    def _draw_chart(self, data: list[tuple[str, int]]) -> None:
        self.chart.delete("all")
        w = max(600, self.chart.winfo_width())
        h = 185
        pad = 28
        max_v = max(1, max(v for _, v in data))
        bar_w = min(70, (w - 2 * pad) / max(1, len(data)) * 0.6)
        step = (w - 2 * pad) / max(1, len(data))
        self.chart.create_line(pad, h - 30, w - pad, h - 30, fill=theme.BORDER, width=1)
        for i, (day, value) in enumerate(data):
            cx = pad + step * (i + 0.5)
            bar_h = (value / max_v) * (h - 70)
            color = theme.ACCENT if value else theme.SURFACE_ALT
            self.chart.create_rectangle(cx - bar_w / 2, h - 30 - bar_h,
                                        cx + bar_w / 2, h - 30, fill=color, outline="")
            self.chart.create_text(cx, h - 30 - bar_h - 10, text=str(value),
                                   fill=theme.TEXT, font=theme.font(9, True))
            self.chart.create_text(cx, h - 14, text=day[5:],
                                   fill=theme.MUTED, font=theme.font(8))

    # ------------------------------------------------------------------ #
    # Post Library
    # ------------------------------------------------------------------ #
    def _build_library(self) -> None:
        frame = self.page_frames["library"]
        outer, body = theme.card(frame, "Browse & Manage All Posts",
                                 "Search topics, filter by status, load drafts into preview, export CSV.")
        row = ttk.Frame(body, style="Card.TFrame")
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, text="Search:", style="Card.TLabel").pack(side="left")
        self.lib_search_var = tk.StringVar()
        self.lib_search_var.trace_add("write", lambda *_: self.load_library())
        ttk.Entry(row, textvariable=self.lib_search_var, width=32).pack(side="left", padx=(6, 14))
        ttk.Label(row, text="Status:", style="Card.TLabel").pack(side="left")
        self.lib_status_var = tk.StringVar(value="all")
        box = ttk.Combobox(row, textvariable=self.lib_status_var,
                           values=["all", "published", "scheduled", "draft", "failed", "unpublished_test"],
                           width=18, state="readonly")
        box.pack(side="left", padx=(6, 14))
        box.bind("<<ComboboxSelected>>", lambda _e: self.load_library())
        ttk.Button(row, text="Refresh", style="Ghost.TButton",
                   command=self.load_library).pack(side="left")

        outer, body = theme.card(frame, "History", expand=True)
        self.lib_tree = self._make_tree(body, ("id", "date", "status", "topic", "fb_id"),
                                        ("ID", "Date", "Status", "Topic", "Facebook ID"),
                                        (55, 105, 130, 430, 170), height=16)
        row = theme.button_row(body)
        ttk.Button(row, text="Load into Approval Preview", style="Accent.TButton",
                   command=self.lib_load_clicked).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Export CSV", command=self.export_library_csv).pack(side="left", padx=8)
        ttk.Button(row, text="Delete Selected Row", style="Danger.TButton",
                   command=self.lib_delete_clicked).pack(side="left", padx=8)

    def load_library(self) -> None:
        try:
            cfg = bridge.load()
            bridge.db.set_db_path(cfg.database_path)
            rows = bridge.db.list_posts(1000)
        except Exception as e:  # noqa: BLE001
            self.notify(str(e), "error", toast=False)
            return
        query = self.lib_search_var.get().strip().lower()
        status = self.lib_status_var.get()
        filtered = [
            r for r in rows
            if (status == "all" or r.get("status") == status)
            and (not query or query in str(r.get("topic", "")).lower()
                 or query in str(r.get("title", "")).lower()
                 or query in str(r.get("post_date", "")).lower())
        ]
        self._lib_rows = filtered
        self._fill_tree(self.lib_tree, [
            (r["id"], r["post_date"], r["status"], r["topic"], r.get("fb_post_id") or "—")
            for r in filtered
        ])

    def _selected_lib_row(self) -> dict | None:
        sel = self.lib_tree.selection()
        if not sel:
            self.notify("Select a row first.", "warn")
            return None
        post_id = int(self.lib_tree.item(sel[0], "values")[0])
        return next((r for r in getattr(self, "_lib_rows", []) if r["id"] == post_id), None)

    def lib_load_clicked(self) -> None:
        row = self._selected_lib_row()
        if not row:
            return
        image = row.get("image_path") or ""
        json_file = Path(image).with_name(f"post-{row['id']}.json") if image else None
        if json_file and json_file.is_file():
            try:
                row.update(json.loads(json_file.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        self.select_page("approve")
        self._show_draft(row)

    def export_library_csv(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Export posts to CSV", defaultextension=".csv",
            filetypes=[("CSV", "*.csv")], initialfile="fb-autopost-history.csv", parent=self)
        if path:
            try:
                analytics.export_csv(getattr(self, "_lib_rows", []), Path(path))
                self.notify("CSV exported.", "ok")
            except Exception as e:  # noqa: BLE001
                self.notify(str(e), "error")

    def lib_delete_clicked(self) -> None:
        row = self._selected_lib_row()
        if not row:
            return
        if not messagebox.askyesno("Delete History Row",
                                   f"Delete database row #{row['id']}? This does NOT delete anything on Facebook.",
                                   parent=self):
            return
        try:
            cfg = bridge.load()
            bridge.db.set_db_path(cfg.database_path)
            bridge.db.delete_post(row["id"])
            self.load_library()
            self.refresh_status()
            self.notify(f"Deleted row #{row['id']}.", "ok")
        except Exception as e:  # noqa: BLE001
            self.notify(str(e), "error")

    # ------------------------------------------------------------------ #
    # Advanced Tools
    # ------------------------------------------------------------------ #
    def _build_tools(self) -> None:
        frame = self.page_frames["tools"]
        outer, body = theme.card(frame, "CLI Command Console",
                                 "Run any built-in command with captured output — great for diagnostics.")
        row = theme.button_row(body)
        self.tool_cmd_var = tk.StringVar(value="check-token")
        ttk.Combobox(row, textvariable=self.tool_cmd_var, width=22, state="readonly",
                     values=["check-token", "generate", "run --dry-run", "list",
                             "schedule-days --days 1", "schedule-week", "refresh --days 7"]).pack(side="left")
        ttk.Label(row, text="Extra args:", style="Muted.TLabel").pack(side="left", padx=(8, 0))
        self.tool_extra_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.tool_extra_var, width=30).pack(side="left", padx=(6, 8))
        ttk.Button(row, text="Run Command", style="Accent.TButton",
                   command=self.run_tool_command).pack(side="left")
        self.tool_output = tk.Text(body, height=10, bg="#0A0F15", fg="#B7C6D6",
                                   insertbackground=theme.TEXT, relief="flat",
                                   borderwidth=8, font=(theme.MONO, 10), wrap="word")
        self.tool_output.pack(fill="x", pady=(10, 0))

        outer, body = theme.card(frame, "Backup & Restore",
                                 "Private zip of .env, config.yaml, posts.db and logs (chmod 600).")
        row = theme.button_row(body)
        ttk.Button(row, text="Backup Now", style="Success.TButton",
                   command=self.backup_now).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Restore from Backup...",
                   command=self.restore_backup).pack(side="left", padx=8)
        ttk.Button(row, text="Open Data Folder",
                   command=self.open_data_folder).pack(side="left", padx=8)
        self.backup_status = ttk.Label(body, text="", style="Muted.TLabel")
        self.backup_status.pack(anchor="w", pady=(8, 0))

    def refresh_tools(self) -> None:
        self.tool_output.delete("1.0", "end")
        self.tool_output.insert("1.0", "Select a command and click 'Run Command'.\n"
                                       "Shortcuts: Ctrl+G generate draft, Ctrl+Enter approve & publish.")

    def run_tool_command(self) -> None:
        import shlex

        raw = f"{self.tool_cmd_var.get()} {self.tool_extra_var.get()}".strip()
        argv = shlex.split(raw)

        def work():
            code, out = bridge.run_cli_argv(argv)
            return code, out

        self.run_job(
            work,
            lambda res: (
                self.tool_output.delete("1.0", "end"),
                self.tool_output.insert("1.0", f"exit={res[0]}\n\n{res[1] or '(no output)'}"),
                self.notify(f"Command '{argv[0]}' finished (exit {res[0]}).",
                            "ok" if res[0] == 0 else "warn"),
                self.refresh_status(),
            ),
            f"Running: {raw}",
        )

    def backup_now(self) -> None:
        try:
            path = analytics.backup_data(root)
            self.backup_status.config(text=f"Last backup: {path}", style="Success.TLabel")
            self.notify("Private backup created.", "ok")
            if self.current_page == "tools":
                self._open_path(path.parent)
        except Exception as e:  # noqa: BLE001
            self.notify(f"Backup failed: {e}", "error")

    def restore_backup(self) -> None:
        path = filedialog.askopenfilename(title="Select backup zip",
                                          filetypes=[("Backup zip", "*.zip")], parent=self)
        if not path:
            return
        if not messagebox.askyesno("Restore Backup",
                                   "Restore .env, config.yaml and posts.db from this backup?\n"
                                   "Current files will be overwritten.", parent=self):
            return
        try:
            restored = analytics.restore_config(Path(path), root)
            self.backup_status.config(text=f"Restored: {', '.join(restored)}", style="Success.TLabel")
            self.notify("Backup restored.", "ok")
            self.load_content_yaml()
            self.load_settings()
            self.refresh_status()
        except Exception as e:  # noqa: BLE001
            self.notify(f"Restore failed: {e}", "error")

    # ------------------------------------------------------------------ #
    # Settings
    # ------------------------------------------------------------------ #
    def _build_settings(self) -> None:
        frame = self.page_frames["settings"]
        outer, body = theme.card(frame, "AI & Posting Settings")
        self.llm_provider_var = tk.StringVar(value="gemini")
        self.llm_model_var = tk.StringVar()
        self.gemini_key_var = tk.StringVar()
        self.openai_key_var = tk.StringVar()
        self.anthropic_key_var = tk.StringVar()
        self.image_provider_var = tk.StringVar(value="pollinations")
        self.timezone_var = tk.StringVar(value="Asia/Karachi")
        self.approval_var = tk.BooleanVar(value=True)
        self.hashtags_comment_var = tk.BooleanVar(value=False)
        self.post_times_var = tk.StringVar()
        self.max_per_day_var = tk.StringVar(value="3")
        self._combo(body, "LLM provider", self.llm_provider_var,
                    ["gemini", "openai", "anthropic", "ollama"])
        self._field(body, "LLM model", self.llm_model_var)
        self._secret_settings = [
            self._field(body, "Gemini API key", self.gemini_key_var, show="•"),
            self._field(body, "OpenAI API key", self.openai_key_var, show="•"),
            self._field(body, "Anthropic API key", self.anthropic_key_var, show="•"),
        ]
        self._combo(body, "Image provider", self.image_provider_var,
                    ["pollinations", "gemini", "openai", "manual"])
        self._field(body, "Timezone", self.timezone_var)
        self._field(body, "Daily post times (HH:MM, ...)", self.post_times_var)
        self._field(body, "Max posts per day", self.max_per_day_var)
        ttk.Checkbutton(body, text="Require approval before publishing (recommended)",
                        variable=self.approval_var).pack(anchor="w", pady=4)
        ttk.Checkbutton(body, text="Place hashtags in the first comment",
                        variable=self.hashtags_comment_var).pack(anchor="w", pady=4)
        ttk.Checkbutton(body, text="Eco Mode (low battery): pause background checks when minimized",
                        variable=self.battery_saver, command=self._battery_toggle).pack(
                            anchor="w", pady=4)
        ttk.Label(body, text="No idle polling — the app only wakes up for your actions or an enabled Auto-Pilot check.",
                  style="Muted.TLabel", wraplength=860, justify="left").pack(anchor="w", pady=(0, 4))
        row = theme.button_row(body)
        ttk.Button(row, text="Save Settings", style="Accent.TButton",
                   command=self.save_settings).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Show / Hide Keys", style="Ghost.TButton",
                   command=self._toggle_settings_keys).pack(side="left", padx=8)

    def _battery_toggle(self) -> None:
        self.eco_label.config(
            text="Eco Mode - low battery use" if self.battery_saver.get()
            else "Eco Mode off - background checks active")
        self._save_ui_state()
        self._sync_timers()

    def _toggle_settings_keys(self) -> None:
        self._settings_keys_shown = not getattr(self, "_settings_keys_shown", False)
        show = "" if self._settings_keys_shown else "•"
        for entry in self._secret_settings:
            entry.config(show=show)

    def load_settings(self) -> None:
        c = load_credentials()
        try:
            cfg = bridge.load()
        except Exception as e:  # noqa: BLE001
            self.notify(str(e), "error")
            return
        self.llm_provider_var.set(c["LLM_PROVIDER"] or cfg.llm.provider)
        self.llm_model_var.set(c["LLM_MODEL"] or cfg.llm.model)
        self.gemini_key_var.set(c["GEMINI_API_KEY"])
        self.openai_key_var.set(c["OPENAI_API_KEY"])
        self.anthropic_key_var.set(c["ANTHROPIC_API_KEY"])
        self.image_provider_var.set(c["IMAGE_PROVIDER"] or cfg.image.provider)
        self.timezone_var.set(cfg.timezone)
        self.post_times_var.set(", ".join(cfg.posting_times()))
        self.max_per_day_var.set(str(cfg.max_posts_per_day))
        self.approval_var.set(cfg.require_approval)
        self.hashtags_comment_var.set(cfg.hashtags_in_comment)

    def save_settings(self) -> None:
        env_values = {
            "LLM_PROVIDER": self.llm_provider_var.get(),
            "LLM_MODEL": self.llm_model_var.get(),
            "GEMINI_API_KEY": self.gemini_key_var.get(),
            "OPENAI_API_KEY": self.openai_key_var.get(),
            "ANTHROPIC_API_KEY": self.anthropic_key_var.get(),
            "IMAGE_PROVIDER": self.image_provider_var.get(),
            "TIMEZONE": self.timezone_var.get(),
            "REQUIRE_APPROVAL": "true" if self.approval_var.get() else "false",
            "HASHTAGS_IN_COMMENT": "true" if self.hashtags_comment_var.get() else "false",
        }
        times = [t.strip() for t in self.post_times_var.get().split(",") if t.strip()]
        yaml_values = {
            "posting.timezone": self.timezone_var.get(),
            "posting.post_times": times or ["20:00"],
        }
        try:
            yaml_values["posting.max_posts_per_day"] = max(0, int(self.max_per_day_var.get() or 1))
        except ValueError:
            pass
        try:
            bridge.save_env_values(env_values)
            bridge.patch_yaml(pages.config_path(), yaml_values)
            self.notify("Settings saved.", "ok")
            self.refresh_status()
        except Exception as e:  # noqa: BLE001
            self.notify(f"Could not save settings: {e}", "error")

    # ------------------------------------------------------------------ #
    # Logs
    # ------------------------------------------------------------------ #
    def _build_logs(self) -> None:
        frame = self.page_frames["logs"]
        outer, body = theme.card(frame, "Activity Log", "Secrets are automatically redacted.", expand=True)
        self.log_text = tk.Text(body, height=24, bg="#0A0F15", fg="#B7C6D6",
                                insertbackground=theme.TEXT, relief="flat",
                                borderwidth=10, font=(theme.MONO, 10))
        self.log_text.pack(fill="both", expand=True)
        row = theme.button_row(body)
        ttk.Button(row, text="Refresh", command=self.refresh_logs).pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Open Log File", style="Ghost.TButton",
                   command=lambda: self._open_path(root / "logs" / "autopost.log")).pack(side="left")

    def refresh_logs(self) -> None:
        text = bridge.tail_log()
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", text)
        self.log_text.see("end")

    def _periodic_log(self) -> None:
        """Kept for callers; live log polling is managed by _poll_logs/_sync_timers."""
        self._sync_timers()


def main() -> None:
    App().mainloop()


if __name__ == "__main__":
    main()
