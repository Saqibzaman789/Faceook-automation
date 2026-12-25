"""Premium dark theme, palette, and reusable Tk/ttk UI builders."""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import ttk

BG = "#0B1017"
SURFACE = "#141C27"
SURFACE_ALT = "#1B2634"
SURFACE_HOVER = "#243244"
BORDER = "#263548"
BORDER_SOFT = "#1E2B3B"
TEXT = "#EDF2F8"
MUTED = "#8FA4BC"
ACCENT = "#1877F2"
ACCENT_HOVER = "#2E8BFF"
ACCENT_SOFT = "#122B4B"
SUCCESS = "#22C55E"
SUCCESS_SOFT = "#123322"
DANGER = "#EF4444"
DANGER_SOFT = "#3A1B1E"
WARNING = "#F59E0B"
WARNING_SOFT = "#3A2C12"
INFO_SOFT = "#142A3C"
FONT = "Segoe UI" if sys.platform == "win32" else "Helvetica Neue"
MONO = "Consolas" if sys.platform == "win32" else "Menlo"

ICONS = {
    "dashboard": "◈",
    "connect": "⚡",
    "yaml": "☰",
    "approve": "✦",
    "schedule": "◷",
    "reels": "▷",
    "insights": "▤",
    "library": "▦",
    "settings": "⚙",
    "logs": "⌨",
    "tools": "⌘",
}


def font(size: int = 10, bold: bool = False) -> tuple[str, int, str]:
    return (FONT, size, "bold" if bold else "normal")


def setup_style(root: tk.Tk) -> ttk.Style:
    root.configure(bg=BG)
    try:
        root.tk.call("tk", "scaling", 1.0)
    except tk.TclError:
        pass

    st = ttk.Style(root)
    available = set(st.theme_names())
    st.theme_use("clam" if "clam" in available else next(iter(available)))

    for style, bg in (
        ("TFrame", BG), ("Card.TFrame", SURFACE), ("Sidebar.TFrame", "#0E1520"),
        ("Header.TFrame", BG), ("Surface.TFrame", SURFACE_ALT),
        ("KPI.TFrame", SURFACE), ("Hero.TFrame", ACCENT_SOFT),
    ):
        st.configure(style, background=bg, relief="flat", borderwidth=1 if "Card" in style or "KPI" in style else 0)
    st.configure("Card.TFrame", bordercolor=BORDER_SOFT)
    st.configure("KPI.TFrame", bordercolor=BORDER)

    label_styles = {
        "TLabel": (BG, TEXT, font(10)),
        "Card.TLabel": (SURFACE, TEXT, font(10)),
        "CardTitle.TLabel": (SURFACE, TEXT, font(12, True)),
        "CardSub.TLabel": (SURFACE, MUTED, font(9)),
        "Muted.TLabel": (SURFACE, MUTED, font(9)),
        "MutedBg.TLabel": (BG, MUTED, font(9)),
        "Title.TLabel": (BG, TEXT, font(19, True)),
        "Subtitle.TLabel": (BG, MUTED, font(10)),
        "Hero.TLabel": (ACCENT_SOFT, TEXT, font(11, True)),
        "HeroSub.TLabel": (ACCENT_SOFT, "#A9C8F5", font(9)),
        "KPI.TLabel": (SURFACE, MUTED, font(9, True)),
        "KPIValue.TLabel": (SURFACE, TEXT, font(20, True)),
        "Success.TLabel": (SURFACE, SUCCESS, font(10, True)),
        "Danger.TLabel": (SURFACE, DANGER, font(10, True)),
        "Warning.TLabel": (SURFACE, WARNING, font(10, True)),
        "Accent.TLabel": (SURFACE, ACCENT_HOVER, font(10, True)),
        "Mono.TLabel": (SURFACE, "#A9C8F5", font(9)),
    }
    for name, (bg, fg, fnt) in label_styles.items():
        st.configure(name, background=bg, foreground=fg, font=fnt)

    st.configure("TEntry", fieldbackground=SURFACE_ALT, background=SURFACE_ALT,
                 foreground=TEXT, insertcolor=TEXT, bordercolor=BORDER,
                 lightcolor=BORDER, darkcolor=BORDER, padding=8, font=font(10))
    st.map("TEntry", bordercolor=[("focus", ACCENT)])

    st.configure("TCombobox", fieldbackground=SURFACE_ALT, background=SURFACE_ALT,
                 foreground=TEXT, arrowcolor=MUTED, bordercolor=BORDER,
                 lightcolor=BORDER, darkcolor=BORDER, padding=6, font=font(10))
    st.map("TCombobox", fieldbackground=[("readonly", SURFACE_ALT)],
           foreground=[("readonly", TEXT)], bordercolor=[("focus", ACCENT)],
           arrowcolor=[("hover", TEXT)])
    root.option_add("*TCombobox*Listbox.background", SURFACE_ALT)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")

    st.configure("TCheckbutton", background=SURFACE, foreground=TEXT,
                 font=font(10), indicatorcolor=SURFACE_ALT)
    st.map("TCheckbutton", indicatorcolor=[("selected", ACCENT)],
           background=[("active", SURFACE)])

    st.configure("TButton", background=SURFACE_ALT, foreground=TEXT,
                 bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                 padding=(14, 8), font=font(10, True))
    st.map("TButton", background=[("hover", SURFACE_HOVER), ("pressed", "#1B2A3C"),
                                  ("disabled", SURFACE)],
           foreground=[("disabled", MUTED)])

    st.configure("Accent.TButton", background=ACCENT, foreground="#FFFFFF",
                 bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
    st.map("Accent.TButton", background=[("hover", ACCENT_HOVER),
                                         ("pressed", "#1266D0"), ("disabled", ACCENT_SOFT)],
           foreground=[("disabled", MUTED)])

    st.configure("Success.TButton", background="#1B7A44", foreground="#FFFFFF",
                 bordercolor=SUCCESS, lightcolor=SUCCESS, darkcolor=SUCCESS)
    st.map("Success.TButton", background=[("hover", "#229453"), ("disabled", SURFACE)])

    st.configure("Danger.TButton", background="#8C2424", foreground="#FEE2E2",
                 bordercolor=DANGER, lightcolor=DANGER, darkcolor=DANGER)
    st.map("Danger.TButton", background=[("hover", "#AA2B2B"), ("disabled", SURFACE)])

    st.configure("Info.TFrame", background=INFO_SOFT)
    st.configure("Info.TLabel", background=INFO_SOFT, foreground="#CFE2FF", font=font(10))

    st.configure("Ghost.TButton", background=SURFACE, foreground=MUTED,
                 bordercolor=BORDER_SOFT, lightcolor=BORDER_SOFT, darkcolor=BORDER_SOFT)
    st.map("Ghost.TButton", background=[("hover", SURFACE_HOVER)], foreground=[("hover", TEXT)])

    st.configure("Treeview", background=SURFACE_ALT, fieldbackground=SURFACE_ALT,
                 foreground=TEXT, bordercolor=BORDER, rowheight=28, font=font(10))
    st.configure("Treeview.Heading", background=SURFACE, foreground=MUTED,
                 bordercolor=BORDER, font=font(9, True))
    st.map("Treeview", background=[("selected", ACCENT)],
           foreground=[("selected", "#FFFFFF")])

    st.configure("TProgressbar", background=ACCENT, troughcolor=SURFACE_ALT,
                 bordercolor=BORDER, lightcolor=ACCENT, darkcolor=ACCENT)
    st.configure("Horizontal.TSeparator", background=BORDER)
    return st


class NavButton(tk.Frame):
    """Sidebar button with icon, active accent bar, and hover states."""

    def __init__(self, master, key: str, label: str, command, **kw):
        super().__init__(master, bg="#0E1520", highlightthickness=0, **kw)
        self.key = key
        self.command = command
        self.active = False
        self.bar = tk.Frame(self, bg="#0E1520", width=3)
        self.bar.pack(side="left", fill="y")
        self.icon = tk.Label(self, text=ICONS.get(key, "•"), bg="#0E1520",
                             fg=MUTED, font=(FONT, 13), width=3)
        self.icon.pack(side="left", padx=(8, 0))
        self.text = tk.Label(self, text=label, bg="#0E1520", fg=MUTED,
                             font=font(11), anchor="w")
        self.text.pack(side="left", fill="x", pady=11)
        for widget in (self, self.bar, self.icon, self.text):
            widget.bind("<Button-1>", lambda _e: self.command())
            widget.bind("<Enter>", self._hover)
            widget.bind("<Leave>", self._leave)

    def set_active(self, active: bool) -> None:
        self.active = active
        bg = SURFACE if active else "#0E1520"
        fg = TEXT if active else MUTED
        self.configure(bg=bg)
        self.bar.configure(bg=ACCENT if active else bg)
        self.icon.configure(bg=bg, fg=ACCENT_HOVER if active else MUTED)
        self.text.configure(bg=bg, fg=fg, font=font(11, active))

    def _hover(self, _e=None) -> None:
        if not self.active:
            self.configure(bg=SURFACE)
            self.bar.configure(bg=SURFACE)
            self.icon.configure(bg=SURFACE, fg=TEXT)
            self.text.configure(bg=SURFACE, fg=TEXT)

    def _leave(self, _e=None) -> None:
        if not self.active:
            self.configure(bg="#0E1520")
            self.bar.configure(bg="#0E1520")
            self.icon.configure(bg="#0E1520", fg=MUTED)
            self.text.configure(bg="#0E1520", fg=MUTED)


def card(parent: tk.Misc, title: str | None = None, subtitle: str | None = None,
         pad: int = 16, expand: bool = False) -> tuple[ttk.Frame, ttk.Frame]:
    """Create a raised dark card and return ``(outer, body)``."""
    outer = ttk.Frame(parent, style="Card.TFrame", padding=pad)
    outer.pack(fill="both" if expand else "x", expand=expand, pady=(0, 14))
    if title:
        ttk.Label(outer, text=title, style="CardTitle.TLabel").pack(anchor="w")
    if subtitle:
        ttk.Label(outer, text=subtitle, style="CardSub.TLabel", wraplength=860,
                  justify="left").pack(anchor="w", pady=(3, 10))
    elif title:
        ttk.Frame(outer, height=8, style="Card.TFrame").pack()
    body = ttk.Frame(outer, style="Card.TFrame")
    body.pack(fill="x" if not expand else "both", expand=expand)
    return outer, body


def kpi_row(parent: tk.Misc) -> ttk.Frame:
    row = ttk.Frame(parent, style="TFrame")
    row.pack(fill="x", pady=(0, 14))
    for _ in range(5):
        row.columnconfigure(_, weight=1, uniform="kpi")
    return row


def kpi_tile(row: ttk.Frame, label: str, value, accent: str = ACCENT_HOVER) -> ttk.Frame:
    tile = ttk.Frame(row, style="KPI.TFrame", padding=(14, 12))
    tile.pack(side="left", fill="x", expand=True, padx=(0, 10))
    tk.Frame(tile, bg=accent, height=3, width=34, highlightthickness=0).pack(anchor="w", pady=(0, 8))
    ttk.Label(tile, text=label, style="KPI.TLabel").pack(anchor="w")
    ttk.Label(tile, text=str(value), style="KPIValue.TLabel").pack(anchor="w", pady=(2, 0))
    return tile


def pill(parent: tk.Misc, text: str, bg: str = SURFACE_ALT, fg: str = MUTED) -> tk.Label:
    return tk.Label(parent, text=text, bg=bg, fg=fg, font=font(9, True), padx=10, pady=4)


def field(parent: tk.Misc, label: str, *, show: str | None = None, width: int = 48) -> tuple[ttk.Frame, ttk.Entry]:
    row = ttk.Frame(parent, style="Card.TFrame")
    row.pack(fill="x", pady=4)
    ttk.Label(row, text=label, style="Card.TLabel", width=32, anchor="w").pack(side="left")
    entry = ttk.Entry(row, show=show, width=width)
    entry.pack(side="left", fill="x", expand=True)
    return row, entry


def combo(parent: tk.Misc, label: str, values: list[str], width: int = 24) -> tuple[ttk.Frame, ttk.Combobox]:
    row = ttk.Frame(parent, style="Card.TFrame")
    row.pack(fill="x", pady=4)
    ttk.Label(row, text=label, style="Card.TLabel", width=32, anchor="w").pack(side="left")
    var = ttk.Combobox(row, values=values, width=width, state="readonly")
    if values:
        var.current(0)
    var.pack(side="left", padx=(0, 8))
    return row, var


def button_row(parent: tk.Misc) -> ttk.Frame:
    row = ttk.Frame(parent, style="Card.TFrame")
    row.pack(fill="x", pady=(12, 2))
    return row


class Toast(tk.Frame):
    """Subtle bottom-right notification that fades away automatically."""

    def __init__(self, master, message: str, kind: str = "ok", duration: int = 4200):
        colors = {"ok": (SUCCESS_SOFT, SUCCESS), "error": (DANGER_SOFT, DANGER),
                  "warn": (WARNING_SOFT, WARNING), "info": (INFO_SOFT, ACCENT_HOVER)}
        bg, fg = colors.get(kind, colors["info"])
        super().__init__(master, bg=bg, highlightbackground=fg, highlightthickness=1)
        tk.Label(self, text=("●  " if kind != "info" else "◆  ") + message[:180],
                 bg=bg, fg=fg, font=font(10, True), anchor="w", justify="left",
                 wraplength=420).pack(padx=14, pady=10)
        self.after(duration, self.destroy)
