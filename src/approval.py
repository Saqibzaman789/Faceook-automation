"""Optional human approval before publishing (CLI y/n).

Kept deliberately simple so it can later be swapped for a Telegram bot.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def show_preview(message: str, image_path: Path | str | None, title: str = "") -> None:
    if title:
        print(f"\n=== {title} ===")
    if image_path:
        print(f"Image: {image_path}")
    print("\n----- CAPTION -----")
    print(message)
    print("-------------------\n")


def open_image(path: Path | str) -> None:
    """Best-effort: open the generated image in the OS viewer."""
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif sys.platform.startswith("win"):
            subprocess.Popen(["cmd", "/c", "start", "", str(path)], shell=False)
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


def approve(message: str, image_path: Path | str | None = None, open_preview: bool = True) -> bool:
    """Return True to publish. Ctrl-C / no input -> False."""
    show_preview(message, image_path)
    if open_preview and image_path:
        open_image(image_path)
    try:
        ans = input("Publish this post? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return ans in {"y", "yes"}
