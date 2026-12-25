"""Read, summarise and safely edit the user's config.yaml (content plan).

The YAML file is the single source of truth for *which Page*, *what content to
create*, and *how/when to publish*. The desktop app exposes it both as simple
forms and as a raw editor with validation + automatic backup.
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from src.config import CONFIG_PATH, load

from . import pages

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def active_config_path() -> Path:
    return pages.config_path()


def read_yaml(path: Path | None = None) -> dict[str, Any]:
    p = Path(path or active_config_path())
    if not p.is_file():
        return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def save_yaml_text(path: Path | None, text: str) -> tuple[bool, str]:
    """Validate YAML before writing; keep a timestamped .bak of the previous file."""
    p = Path(path or active_config_path())
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return False, f"Invalid YAML: {e}"
    if not isinstance(data, dict):
        return False, "config.yaml must contain a YAML mapping at the top level."

    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_file():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(p, p.with_name(f"config.yaml.bak-{stamp}"))
    tmp = p.with_suffix(".yaml.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)
    return True, "Saved config.yaml (previous version backed up)."


def as_lines(values: Any) -> str:
    if isinstance(values, (list, tuple)):
        return ", ".join(str(v).strip() for v in values if str(v).strip())
    return str(values or "").strip()


def from_lines(text: str) -> list[str]:
    return [part.strip() for part in str(text).split(",") if part.strip()]


def summary(path: Path | None = None) -> dict[str, Any]:
    """Return a UI-friendly view of the active Page's config (v4, v3 and v2 compatible)."""
    cfg = load()
    target = Path(path or active_config_path())
    raw = read_yaml(target)
    weekly = raw.get("weekly_plan") or cfg.weekly_plan or {}
    return {
        "path": str(target),
        "page_name": cfg.page_name,
        "page_url": cfg.page_url,
        "tagline": cfg.tagline,
        "watermark": cfg.watermark_text,
        "niche": cfg.niche,
        "audience": cfg.audience,
        "language": cfg.language,
        "tone": cfg.tone,
        "pillars": list(cfg.content_pillars),
        "weekly_plan": weekly,
        "formats": list((cfg.formats or {}).keys()),
        "post_times": cfg.posting_times(),
        "timezone": cfg.timezone,
        "max_posts_per_day": cfg.max_posts_per_day,
        "publish_mode": cfg.publish_mode,
        "require_approval": cfg.require_approval,
        "reels_enabled": bool(cfg.reels.enabled),
        "reels_mode": cfg.reels.mode,
        "voice_style": cfg.reels.voice,
        "hashtags_count": cfg.hashtags_count,
    }


def structured_updates(
    page_name: str,
    page_url: str,
    tagline: str,
    niche: str,
    pillars: str,
    audience: str,
    language: str,
    post_times: str,
    timezone: str,
    max_posts_per_day: str,
    publish_mode: str,
    weekly: dict[str, tuple[str, str]],
    reels_enabled: bool,
    reels_mode: str,
    voice_style: str,
    auto_publish: bool,
    watermark: str = "",
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build the YAML + .env updates from the Content YAML form."""
    yaml_updates: dict[str, Any] = {
        "brand.name": page_name,
        "brand.page_url": page_url,
        "brand.tagline": tagline,
        "brand.watermark": watermark,
        "content.niche": niche,
        "content.pillars": from_lines(pillars),
        "audience.target": from_lines(audience),
        "audience.language": language,
        "posting.post_times": from_lines(post_times) or ["20:00"],
        "posting.timezone": timezone,
        "posting.publish_mode": publish_mode,
        "reels.enabled": reels_enabled,
        "reels.mode": reels_mode,
        "reels.voice.style": voice_style,
    }
    try:
        yaml_updates["posting.max_posts_per_day"] = max(0, int(max_posts_per_day or 1))
    except ValueError:
        pass
    for day, (topic, fmt) in weekly.items():
        if topic:
            yaml_updates[f"weekly_plan.{day}.topic"] = topic
        if fmt:
            yaml_updates[f"weekly_plan.{day}.format"] = fmt

    env_updates = {
        "REQUIRE_APPROVAL": "false" if auto_publish else "true",
        "REELS_ENABLED": "true" if reels_enabled else "false",
        "TIMEZONE": timezone,
    }
    return yaml_updates, env_updates
