"""Resolve the writable application data folder for the desktop app.

Running from source uses the repository root (so the GUI shares the same .env,
config.yaml, database and output as the CLI). A frozen PyInstaller build uses a
per-user folder that is always writable even when the app lives in
``C:\\Program Files`` or a read-only macOS DMG.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "FB AutoPost"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Folder containing bundled read-only defaults (PyInstaller _MEIPASS)."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def user_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.getenv("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "FBAutoPost"


def prepare_root() -> Path:
    """Create the data directory, seed defaults once, and export FB_APP_ROOT.

    Must be called *before* importing ``src`` or ``main`` so every module reads
    the same root.
    """
    if not is_frozen():
        root = Path(__file__).resolve().parent.parent
    else:
        root = user_data_dir()

    for sub in ("data", "logs", "output", "sites", "manual_images", "assets/fonts"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    bundled = bundle_dir()
    defaults = (
        ("config.yaml", "config.yaml"),
        (".env.example", ".env.example"),
        ("assets/fonts", "assets/fonts"),
        ("assets/app.png", "assets/app.png"),
        ("assets/app.ico", "assets/app.ico"),
        ("assets/app.icns", "assets/app.icns"),
    )
    for src_rel, dst_rel in defaults:
        src = bundled / src_rel
        dst = root / dst_rel
        if not src.exists() or dst.exists():
            continue
        if src.is_dir():
            for item in src.iterdir():
                target = dst / item.name
                if item.is_file() and not target.exists():
                    shutil.copy2(item, target)
        else:
            shutil.copy2(src, dst)

    os.environ["FB_APP_ROOT"] = str(root)
    return root
