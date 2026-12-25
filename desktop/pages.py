"""Per-Page profiles for the desktop app.

Every connected Facebook Page gets its own folder under ``sites/<slug>/`` with:

- ``config.yaml`` — that Page's content plan, weekly calendar, publish mode and schedule
- ``.env`` — that Page's App ID, App Secret, Page Token and page-specific settings
- ``page.json`` — connection metadata for the Page switcher
- ``data/posts.db`` and ``output/`` — isolated history and generated media

The core pipeline already supports ``FB_SITE=<slug>`` via ``src.config.load()``;
this module manages those profiles and the active Page selection.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv, set_key

from src.config import CONFIG_PATH, ENV_PATH, ROOT, SITES_DIR

SHARED_ENV_KEYS = (
    "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "LLM_PROVIDER", "LLM_MODEL", "IMAGE_PROVIDER", "IMAGE_MODEL",
    "OLLAMA_HOST", "REELS_AUDIO_PATH",
)
MANAGED_ENV_KEYS = (
    "FB_APP_ID", "FB_APP_SECRET", "FB_PAGE_ID", "FB_PAGE_TOKEN", "FB_GRAPH_VERSION",
    "REQUIRE_APPROVAL", "REELS_ENABLED", "TIMEZONE", "HASHTAGS_IN_COMMENT",
    *SHARED_ENV_KEYS,
)
_SAFE_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def bundle_default_config() -> Path:
    """Read-only default config.yaml bundled with the app installer."""
    import sys

    meipass = getattr(sys, "_MEIPASS", None)
    bundled = Path(meipass) if meipass else ROOT
    return bundled / "config.yaml"


def validate_slug(slug: str) -> str:
    slug = str(slug or "").strip()
    if not _SAFE_SLUG.match(slug):
        raise ValueError(f"Invalid Page profile name: {slug!r}")
    return slug


def site_dir(slug: str) -> Path:
    return SITES_DIR / validate_slug(slug)


def config_path(slug: str | None = None) -> Path:
    """Active Page's config.yaml (or root config.yaml in single-page mode)."""
    key = active_slug() if slug is None else slug
    return site_dir(key) / "config.yaml" if key else CONFIG_PATH


def env_path(slug: str | None = None) -> Path:
    """Active Page's .env (or root .env in single-page mode)."""
    key = active_slug() if slug is None else slug
    return site_dir(key) / ".env" if key else ENV_PATH


def active_slug() -> str:
    return os.getenv("FB_SITE", "").strip()


def reload_env(slug: str | None = None) -> None:
    """Load root .env first, then let the active Page's .env override it."""
    for key in MANAGED_ENV_KEYS:
        os.environ.pop(key, None)
    load_dotenv(ENV_PATH, override=True)
    if slug:
        load_dotenv(env_path(slug), override=True)


def set_active(slug: str | None) -> str:
    """Select the active Page for the GUI and every CLI/pipeline call."""
    key = validate_slug(slug) if slug else ""
    if key and not (site_dir(key) / "config.yaml").is_file():
        raise RuntimeError(f"Page config not found: {site_dir(key) / 'config.yaml'}")
    if key:
        os.environ["FB_SITE"] = key
    else:
        os.environ.pop("FB_SITE", None)
    reload_env(key)
    return key


def _slugify(page_name: str, page_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (page_name or "").lower()).strip("-")[:36] or "page"
    tail = re.sub(r"[^a-z0-9]", "", (page_id or "").lower())[-8:] or "site"
    return f"{base}-{tail}"


def _unique_slug(page_name: str, page_id: str) -> str:
    slug = _slugify(page_name, page_id)
    candidate = slug
    n = 2
    while (SITES_DIR / candidate / "page.json").is_file():
        meta = json.loads((SITES_DIR / candidate / "page.json").read_text(encoding="utf-8"))
        if str(meta.get("page_id") or "") == str(page_id or "") and page_id:
            return candidate
        candidate = f"{slug[:40]}-{n}"
        n += 1
    return candidate


def _seed_config(path: Path, page_name: str) -> None:
    """Copy the bundled default config.yaml and brand it for this Page."""
    default = bundle_default_config()
    if path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if default.is_file():
        shutil.copy2(default, path)
    else:
        path.write_text("brand:\n  name: Facebook Page\n", encoding="utf-8")
    if page_name:
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines(keepends=True)
        in_brand = False
        for i, line in enumerate(lines):
            stripped = line.rstrip("\r\n")
            if re.match(r"^[A-Za-z0-9_-]+\s*:", stripped):
                in_brand = stripped.split(":", 1)[0].strip() == "brand"
            elif in_brand and re.match(r"^(\s*)name\s*:", stripped):
                m = re.match(r"^(\s*name\s*:)(.*?)(\r?\n?)$", line)
                if m:
                    comment = ""
                    if "#" in m.group(2):
                        comment = "  " + m.group(2)[m.group(2).index("#"):].strip()
                    lines[i] = f"{m.group(1)} {json.dumps(page_name, ensure_ascii=False)}{comment}{m.group(3)}"
                break
        path.write_text("".join(lines), encoding="utf-8")


def _write_env(path: Path, values: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("", encoding="utf-8")
    for key, value in values.items():
        if value:
            set_key(str(path), key, str(value).strip())
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def list_pages() -> list[dict[str, Any]]:
    """Return all saved Page profiles (including legacy site folders)."""
    if not SITES_DIR.is_dir():
        return []
    pages: list[dict[str, Any]] = []
    for folder in sorted(SITES_DIR.iterdir()):
        if not folder.is_dir() or not _SAFE_SLUG.match(folder.name):
            continue
        meta_file = folder / "page.json"
        meta: dict[str, Any] = {}
        if meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
        meta.setdefault("slug", folder.name)
        meta.setdefault("page_name", folder.name)
        meta.setdefault("page_id", "")
        meta["yaml_path"] = str(folder / "config.yaml")
        meta["env_path"] = str(folder / ".env")
        meta["has_yaml"] = (folder / "config.yaml").is_file()
        meta["active"] = folder.name == active_slug()
        pages.append(meta)
    return pages


def upsert_page(
    page_name: str,
    page_id: str,
    app_id: str,
    app_secret: str,
    page_token: str,
    graph_version: str = "v23.0",
) -> dict[str, Any]:
    """Create or update the dedicated profile (config.yaml + .env) for one Page."""
    SITES_DIR.mkdir(parents=True, exist_ok=True)
    existing = next((p for p in list_pages()
                     if page_id and str(p.get("page_id")) == str(page_id)), None)
    slug = existing["slug"] if existing else _unique_slug(page_name, page_id)
    folder = site_dir(slug)
    for sub in ("data", "output", "manual_images"):
        (folder / sub).mkdir(parents=True, exist_ok=True)

    _seed_config(folder / "config.yaml", page_name)
    values = {
        "FB_APP_ID": app_id,
        "FB_APP_SECRET": app_secret,
        "FB_PAGE_TOKEN": page_token,
        "FB_PAGE_ID": page_id,
        "FB_GRAPH_VERSION": graph_version or "v23.0",
    }
    # Inherit shared AI settings from root .env so a new Page works immediately.
    from dotenv import dotenv_values
    root_env = dotenv_values(ENV_PATH) if ENV_PATH.is_file() else {}
    for key in SHARED_ENV_KEYS:
        val = root_env.get(key) or os.getenv(key) or ""
        if val:
            values[key] = val
    _write_env(folder / ".env", values)

    meta = {
        "slug": slug,
        "page_name": page_name or (existing or {}).get("page_name") or slug,
        "page_id": str(page_id or ""),
        "app_id": app_id,
        "graph_version": graph_version or "v23.0",
        "connected_at": (existing or {}).get("connected_at") or datetime.now().isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    (folder / "page.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return meta


def delete_page(slug: str) -> None:
    """Delete a Page profile after the caller has confirmed."""
    folder = site_dir(slug)
    if not folder.is_dir():
        raise RuntimeError(f"Page profile not found: {slug}")
    if active_slug() == slug:
        set_active(None)
    shutil.rmtree(folder)
