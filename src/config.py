"""Load secrets from .env and settings from config.yaml into one object.

Secrets never get logged. ``mask()`` exists so we can safely show a token's
shape (first/last few chars) without ever revealing it.

config.yaml is treated as extensible: every recognised key has a default, so
older/minimal files keep working while richer files (series, weekly_plan,
formats, overlay, quality, ...) unlock extra features.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
CONFIG_PATH = ROOT / "config.yaml"
SITES_DIR = ROOT / "sites"

load_dotenv(ENV_PATH)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _env(key: str, default: str | None = None) -> str | None:
    val = os.getenv(key)
    if val is None or val == "":
        return default
    return val


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None or val == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def mask(secret: str | None) -> str:
    """Return a safe preview of a secret for logs: never the full value."""
    if not secret:
        return "<unset>"
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}...{secret[-4:]} (len={len(secret)})"


@dataclass
class FacebookConfig:
    app_id: str | None = None
    app_secret: str | None = None
    page_id: str | None = None
    page_token: str | None = None
    graph_version: str = "v23.0"

    @property
    def graph_base(self) -> str:
        return f"https://graph.facebook.com/{self.graph_version}"

    @property
    def app_token(self) -> str:
        return f"{self.app_id}|{self.app_secret}"


@dataclass
class LLMConfig:
    provider: str = "gemini"
    model: str = "gemini-2.5-flash"
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    ollama_host: str = "http://localhost:11434"


@dataclass
class ImageConfig:
    provider: str = "pollinations"
    model: str | None = None


@dataclass
class Config:
    facebook: FacebookConfig
    llm: LLMConfig
    image: ImageConfig

    # -- config.yaml: brand ------------------------------------------------
    page_name: str = "My Page"
    page_url: str = ""
    tagline: str = ""
    brand_colors: list[str] = field(default_factory=list)
    watermark_text: str = ""

    # -- audience & voice --------------------------------------------------
    niche: str = ""
    audience: str = ""
    level: str = ""
    language: str = "english"
    roman_urdu_hint: bool = False
    tone: str = ""
    avoid_topics: list[str] = field(default_factory=list)

    # -- content strategy --------------------------------------------------
    content_pillars: list[str] = field(default_factory=lambda: ["daily motivation"])
    series: dict = field(default_factory=dict)
    weekly_plan: dict = field(default_factory=dict)
    formats: dict = field(default_factory=dict)
    card_templates: dict = field(default_factory=dict)
    format_pillar: dict = field(default_factory=dict)
    hook_patterns: list[str] = field(default_factory=list)
    hook_rules: list[str] = field(default_factory=list)
    caption_rules: dict = field(default_factory=dict)
    cta_options: list[str] = field(default_factory=list)
    first_comment: dict = field(default_factory=dict)

    # -- hashtags ----------------------------------------------------------
    hashtags_count: int = 6
    fixed_hashtags: list[str] = field(default_factory=list)
    hashtag_style: str = ""

    # -- image -------------------------------------------------------------
    image_style: str = ""
    image_rules: list[str] = field(default_factory=list)
    image_size: tuple[int, int] = (1080, 1350)
    overlay_title: bool = False
    overlay: dict = field(default_factory=dict)

    # -- quality / posting -------------------------------------------------
    quality: dict = field(default_factory=dict)
    post_time: str = "20:00"
    extra_post_times: list[str] = field(default_factory=list)
    post_times: list[str] = field(default_factory=list)
    max_posts_per_day: int = 1
    test_window_weeks: int = 0

    # -- behaviour ---------------------------------------------------------
    timezone: str = "Asia/Karachi"
    require_approval: bool = True
    hashtags_in_comment: bool = False
    root: Path = ROOT
    site_name: str = ""
    database_path: Path = field(default_factory=lambda: ROOT / "data" / "posts.db")

    # -- helpers -----------------------------------------------------------
    def pillar_for_day(self, day_index: int) -> str:
        if not self.content_pillars:
            return "daily motivation"
        return self.content_pillars[day_index % len(self.content_pillars)]

    def _rotation_formats(self, exclude: str | None = None) -> list[str]:
        """Formats used for the extra daily slots: recap formats are only used
        when the day's theme explicitly picks them, so a 'weekly recap' doesn't
        show up every single day."""
        order = []
        for name, entry in (self.formats or {}).items():
            if isinstance(entry, dict) and entry.get("recap"):
                continue
            if name != exclude:
                order.append(name)
        return order or list((self.formats or {}).keys())

    def plan_for_day(self, day_index: int, slot_index: int = 0) -> tuple[str, str | None]:
        """Return ``(pillar, format_name)`` for a day/slot.

        ``day_index`` is a ``date.toordinal()`` value so the weekday can be
        derived. The first slot of each day follows ``weekly_plan`` (the
        weekday's theme); extra slots rotate through the non-recap ``formats``
        (skipping today's theme) so every day's posts stay varied.
        """
        try:
            weekday = date.fromordinal(day_index).weekday()  # 0 = Monday
        except (ValueError, OverflowError):
            weekday = 0
        weekday_plan = (self.weekly_plan or {}).get(WEEKDAYS[weekday])
        theme_fmt = (weekday_plan or {}).get("format") if weekday_plan else None
        if slot_index <= 0:
            pillar = (weekday_plan or {}).get("pillar") or self.pillar_for_day(day_index)
            return pillar, theme_fmt

        order = self._rotation_formats(exclude=theme_fmt)
        if not order:
            return self.pillar_for_day(day_index), None
        fmt = order[(day_index * 37 + slot_index - 1) % len(order)]
        pillar = (self.format_pillar or {}).get(fmt) or self.pillar_for_day(day_index)
        return pillar, fmt

    def series_for(self, pillar: str) -> str:
        return self.series.get(pillar, "") if self.series else ""

    def format_structure(self, format_name: str | None) -> str:
        if not format_name:
            return ""
        entry = self.formats.get(format_name) or {}
        return entry.get("structure", "") if isinstance(entry, dict) else str(entry)

    def format_angle(self, format_name: str | None, seed: int = 0) -> str:
        """Pick one of a format's ``angles`` deterministically (for recap variety)."""
        if not format_name:
            return ""
        entry = self.formats.get(format_name) or {}
        if not isinstance(entry, dict):
            return ""
        angles = entry.get("angles") or []
        if not angles:
            return ""
        return str(angles[seed % len(angles)])

    def caption_word_range(self) -> tuple[int, int]:
        rng = self.caption_rules.get("length_words") if self.caption_rules else None
        if isinstance(rng, (list, tuple)) and len(rng) == 2:
            return int(rng[0]), int(rng[1])
        return (40, 240)

    def posting_times(self) -> list[str]:
        """Times to post today, capped by max_posts_per_day."""
        times = self.post_times or [self.post_time]
        if self.max_posts_per_day and self.max_posts_per_day > 0:
            times = times[: self.max_posts_per_day]
        return times

    def banned_phrases(self) -> list[str]:
        return list(self.caption_rules.get("banned_phrases") or []) if self.caption_rules else []

    def as_dict(self) -> dict:
        """A log-safe representation (no secrets)."""
        return {
            "page_name": self.page_name,
            "niche": self.niche,
            "language": self.language,
            "llm_provider": self.llm.provider,
            "llm_model": self.llm.model,
            "image_provider": self.image.provider,
            "post_time": self.post_time,
            "timezone": self.timezone,
            "require_approval": self.require_approval,
            "graph_version": self.facebook.graph_version,
            "page_id": self.facebook.page_id,
            "page_token": mask(self.facebook.page_token),
        }


def _post_times(y: dict) -> list[str]:
    """List of HH:MM times to post, from post_times (preferred) or legacy keys."""
    times = list(y.get("post_times") or [])
    if not times:
        base = y.get("post_time", "20:00")
        times = [str(base)] + [str(t) for t in (y.get("extra_post_times") or [])]
    seen, out = set(), []
    for t in times:
        t = str(t).strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _load_yaml(path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _site_path(site: str | None) -> Path | None:
    """Resolve the sites/<name> folder, or None for the default single-page setup."""
    name = site or os.getenv("FB_SITE") or ""
    name = name.strip()
    if not name:
        return None
    d = SITES_DIR / name
    if not d.exists():
        raise RuntimeError(f"Site folder not found: {d} (run ./fb new-site <name>)")
    return d


def load(require_token: bool = False, site: str | None = None) -> Config:
    """Load config from .env + config.yaml.

    With no site this uses the root ``.env`` / ``config.yaml`` (single page).
    With ``site="name"`` (or env ``FB_SITE``) it loads ``sites/<name>/.env``
    and ``sites/<name>/config.yaml``, and keeps that page's output + database
    in its own folder. Root ``.env`` is still loaded first so shared keys like
    ``GEMINI_API_KEY`` don't need to be duplicated.

    Set ``require_token=True`` when the caller truly needs FB credentials
    (e.g. live publishing) so we fail fast with a clear message.
    """
    site_dir = _site_path(site)
    root = site_dir or ROOT
    y = _load_yaml(site_dir / "config.yaml" if site_dir else CONFIG_PATH)

    # Root .env is already loaded at import; reload it, then let the site's
    # .env override page-specific values (FB_PAGE_ID, FB_PAGE_TOKEN, ...).
    load_dotenv(ENV_PATH)
    if site_dir:
        load_dotenv(site_dir / ".env", override=True)

    fb = FacebookConfig(
        app_id=_env("FB_APP_ID"),
        app_secret=_env("FB_APP_SECRET"),
        page_id=_env("FB_PAGE_ID"),
        page_token=_env("FB_PAGE_TOKEN"),
        graph_version=_env("FB_GRAPH_VERSION", "v23.0"),
    )
    llm = LLMConfig(
        provider=(_env("LLM_PROVIDER", "gemini") or "gemini").lower(),
        model=_env("LLM_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash",
        gemini_api_key=_env("GEMINI_API_KEY"),
        openai_api_key=_env("OPENAI_API_KEY"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        ollama_host=_env("OLLAMA_HOST", "http://localhost:11434") or "http://localhost:11434",
    )
    img = ImageConfig(
        provider=(_env("IMAGE_PROVIDER", "pollinations") or "pollinations").lower(),
        model=_env("IMAGE_MODEL"),
    )

    size = y.get("image_size", [1080, 1350])
    cfg = Config(
        facebook=fb,
        llm=llm,
        image=img,
        page_name=y.get("page_name", "My Page"),
        page_url=y.get("page_url", ""),
        tagline=y.get("tagline", ""),
        brand_colors=list(y.get("brand_colors") or []),
        watermark_text=y.get("watermark_text", ""),
        niche=y.get("niche", ""),
        audience=y.get("audience", ""),
        level=y.get("level", ""),
        language=y.get("language", "english"),
        roman_urdu_hint=bool(y.get("roman_urdu_hint", False)),
        tone=y.get("tone", ""),
        avoid_topics=list(y.get("avoid_topics") or []),
        content_pillars=list(y.get("content_pillars") or ["daily motivation"]),
        series=dict(y.get("series") or {}),
        weekly_plan=dict(y.get("weekly_plan") or {}),
        formats=dict(y.get("formats") or {}),
        card_templates=dict(y.get("card_templates") or {}),
        hook_patterns=list(y.get("hook_patterns") or []),
        hook_rules=list(y.get("hook_rules") or []),
        caption_rules=dict(y.get("caption_rules") or {}),
        cta_options=list(y.get("cta_options") or []),
        first_comment=dict(y.get("first_comment") or {}),
        hashtags_count=int(y.get("hashtags_count", 6)),
        fixed_hashtags=list(y.get("fixed_hashtags") or []),
        hashtag_style=y.get("hashtag_style", ""),
        image_style=y.get("image_style", ""),
        image_rules=list(y.get("image_rules") or []),
        image_size=(int(size[0]), int(size[1])),
        overlay_title=bool(y.get("overlay_title", False)),
        overlay=dict(y.get("overlay") or {}),
        quality=dict(y.get("quality") or {}),
        post_time=str(y.get("post_time", "20:00")),
        extra_post_times=list(y.get("extra_post_times") or []),
        post_times=_post_times(y),
        max_posts_per_day=int(y.get("max_posts_per_day", 1)),
        test_window_weeks=int(y.get("test_window_weeks", 0)),
        timezone=y.get("timezone") or _env("TIMEZONE", "Asia/Karachi") or "Asia/Karachi",
        require_approval=_env_bool("REQUIRE_APPROVAL", True),
        hashtags_in_comment=_env_bool("HASHTAGS_IN_COMMENT", False),
        root=root,
        site_name=site_dir.name if site_dir else os.getenv("FB_SITE", "").strip(),
        database_path=root / "data" / "posts.db",
    )

    if require_token and not cfg.facebook.page_token:
        raise RuntimeError(
            "FB_PAGE_TOKEN is not set. Run scripts/setup_token.py first (see README)."
        )
    fp: dict[str, str] = {}
    for plan in (cfg.weekly_plan or {}).values():
        if isinstance(plan, dict) and plan.get("format") and plan.get("pillar"):
            fp[plan["format"]] = plan["pillar"]
    cfg.format_pillar = fp
    return cfg
