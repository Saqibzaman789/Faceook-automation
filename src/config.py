"""Load secrets from .env and settings from config.yaml into one object.

Secrets never get logged. ``mask()`` exists so we can safely show a token's
shape (first/last few chars) without ever revealing it.

config.yaml is treated as extensible: every recognised key has a default, so
older/minimal files keep working while richer files (series, weekly_plan,
formats, overlay, quality, ...) unlock extra features.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from dotenv import load_dotenv

# Packaged desktop builds point FB_APP_ROOT at a writable user data folder;
# running from source keeps the repository root as before.
ROOT = Path(os.getenv("FB_APP_ROOT") or Path(__file__).resolve().parent.parent)
ENV_PATH = ROOT / ".env"
CONFIG_PATH = ROOT / "config.yaml"
SITES_DIR = ROOT / "sites"

load_dotenv(ENV_PATH)

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Formats that render a multi-question quiz card (v3 config).
QUIZ_FORMATS = {
    # v3 format names
    "multiple_choice_quiz",
    "vocabulary_quiz",
    "spelling_quiz",
    "fill_blank_quiz",
    "mixed_quiz",
    "quiz_fill_blank",
    # v4 format names (master config)
    "multiple_choice",
    "vocabulary_quiz",
    "spelling_quiz",
    "grammar_quiz",
    "fill_blank",
    "mixed_quiz",
    "confusing_words",
    "sentence_correction",
}

# Facebook demotes engagement bait. Kept as a safe default for configs (v3)
# that do not list their own banned phrases.
DEFAULT_BANNED_PHRASES = [
    "like if you agree",
    "like and share",
    "share to get",
    "tag a friend",
    "tag 3 friends",
    "comment yes",
    "type amen",
    "share this or",
]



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
class ReelsConfig:
    """Settings for turning each new post into a narrated Facebook Reel."""

    enabled: bool = False
    # "reel_only" replaces the photo post; "both" also keeps the photo post.
    mode: str = "both"
    # Local Islamic audio (nasheed/tilawat) mixed quietly under the voice.
    audio_path: str = ""
    background_volume: float = 0.12
    tts_model: str = "gemini-3.8-flash-tts"
    tts_provider: str = "gemini"  # gemini | say | auto (say = local Samantha)
    local_voice: str = "Samantha"
    local_rate: int = 180  # words/minute for the local narrator (slightly slow)
    voice: str = "English female, calm and friendly"
    pace: str = "slightly slow, professional"
    # 0 = follow quiz.questions_per_post; >0 overrides it for reels only.
    questions_per_reel: int = 0
    fps: int = 30
    max_duration: int = 90

    # Per-question reveal mode (one question at a time, answer spoken + shown).
    reveal_mode: bool = True
    thinking_pause: float = 4.0
    answer_hold: float = 2.5
    closing_hold: float = 3.0
    fade_seconds: float = 0.35
    explanation_max_words: int = 18
    # Visual style knobs; filled from config.yaml so the reference look can be
    # tuned without touching code.
    style: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict | None, env: dict | None = None) -> "ReelsConfig":
        d = dict(data or {})
        env = env if env is not None else os.environ
        obj = cls()
        obj.enabled = bool(d.get("enabled", obj.enabled))
        obj.mode = str(d.get("mode", obj.mode)).lower()
        obj.audio_path = str(d.get("audio_path", obj.audio_path) or "")
        obj.voice = str(d.get("voice", obj.voice) or obj.voice)
        obj.tts_model = str(d.get("tts_model", obj.tts_model) or obj.tts_model)
        obj.tts_provider = str(d.get("tts_provider", obj.tts_provider) or obj.tts_provider).lower()
        obj.local_voice = str(d.get("local_voice", obj.local_voice) or obj.local_voice)
        obj.local_rate = int(d.get("local_rate", obj.local_rate) or obj.local_rate)
        obj.pace = str(d.get("pace", obj.pace) or obj.pace)
        for key in ("background_volume", "fps", "max_duration", "thinking_pause",
                    "answer_hold", "closing_hold", "fade_seconds", "explanation_max_words",
                    "questions_per_reel"):
            try:
                setattr(obj, key, type(getattr(obj, key))(d.get(key, getattr(obj, key))))
            except (TypeError, ValueError):
                pass
        for key in ("enabled", "reveal_mode"):
            if key in d:
                setattr(obj, key, bool(d[key]))
        obj.style = dict(d.get("style") or {})
        # Environment overrides make it easy to point at a freshly supplied file.
        if env.get("REELS_ENABLED"):
            obj.enabled = _env_bool("REELS_ENABLED", False) if env is os.environ else str(
                env["REELS_ENABLED"]
            ).strip().lower() in {"1", "true", "yes", "on"}
        if env.get("REELS_AUDIO_PATH"):
            obj.audio_path = str(env["REELS_AUDIO_PATH"])
        return obj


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
    quiz: dict = field(default_factory=dict)
    content_schema: dict = field(default_factory=dict)

    # -- config.yaml v4: nested master-config sections --------------------
    brand_info: dict = field(default_factory=dict)
    audience_info: dict = field(default_factory=dict)
    content_objectives: list[str] = field(default_factory=list)
    content_originality: dict = field(default_factory=dict)
    hooks: dict = field(default_factory=dict)
    captions_cfg: dict = field(default_factory=dict)
    hashtags_cfg: dict = field(default_factory=dict)
    quiz_design: dict = field(default_factory=dict)
    engagement: dict = field(default_factory=dict)
    brand_consistency: dict = field(default_factory=dict)
    final_goal: dict = field(default_factory=dict)

    # -- hashtags ----------------------------------------------------------
    hashtags_count: int = 6
    fixed_hashtags: list[str] = field(default_factory=list)
    hashtag_style: str = ""
    hashtag_suggestions: list[str] = field(default_factory=list)

    # -- image -------------------------------------------------------------
    image_style: str = ""
    image_rules: list[str] = field(default_factory=list)
    image_prompt: dict = field(default_factory=dict)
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
    posting: dict = field(default_factory=dict)
    testing: dict = field(default_factory=dict)
    require_image: bool = True
    require_caption: bool = True
    publish_mode: str = "scheduled"
    cleanup_after_publish: bool = True

    # -- reels -------------------------------------------------------------
    reels: ReelsConfig = field(default_factory=ReelsConfig)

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
        """Series name for a pillar.

        v2 configs key ``series`` by the exact pillar text; v3 configs (quiz
        edition) use short slugs (``grammar``, ``fill_blanks``) while
        ``weekly_plan`` uses display names ("Grammar Quiz"). Match both.
        """
        if not self.series:
            return ""
        if pillar in self.series:
            return self.series[pillar]

        stop = {"quiz", "challenge", "test", "the", "a", "an", "in", "of", "and", "correct"}

        def tokens(value: str) -> set[str]:
            return {t for t in re.findall(r"[a-z0-9]+", str(value).lower().replace("_", " ")) if t}

        target = tokens(pillar) - stop
        best_value, best_score = "", 0
        for key, value in self.series.items():
            for candidate in (key, value):
                cand = tokens(candidate) - stop
                if not cand:
                    continue
                score = len(target & cand)
                if score > best_score:
                    best_score, best_value = score, str(value)
        return best_value

    # -- quiz (v3 config) --------------------------------------------------
    def is_quiz_format(self, format_name: str | None) -> bool:
        return bool(format_name) and str(format_name) in QUIZ_FORMATS

    def quiz_questions_per_post(self) -> int:
        try:
            return max(1, int((self.quiz or {}).get("questions_per_post", 5)))
        except (TypeError, ValueError):
            return 5

    def quiz_options_per_question(self) -> int:
        try:
            return max(2, int((self.quiz or {}).get("options_per_question", 3)))
        except (TypeError, ValueError):
            return 3

    def quiz_option_labels(self) -> list[str]:
        labels = [str(x) for x in ((self.quiz or {}).get("option_labels") or [])]
        if not labels:
            labels = list("ABCDEFGH")[: self.quiz_options_per_question()]
        return labels

    def quiz_rules(self) -> list[str]:
        return [str(r) for r in ((self.quiz or {}).get("question_rules") or [])]

    def show_quiz_answers(self) -> bool:
        """Whether the correct option is printed on the image/card.

        v4 keeps this under ``quiz.show_correct_answer_on_image`` and
        ``quiz_design.answer_reveal.show_on_main_image``; older configs use
        ``quiz.show_correct_answer``. Default stays True for old configs.
        """
        quiz = self.quiz or {}
        for key in ("show_correct_answer_on_image", "show_on_main_image", "show_correct_answer"):
            if key in quiz:
                return bool(quiz[key])
        reveal = (self.quiz_design or {}).get("answer_reveal") or {}
        if "show_on_main_image" in reveal:
            return bool(reveal["show_on_main_image"])
        return True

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


def _as_list(value) -> list:
    """YAML-friendly list coercion (single value -> one-item list)."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


_BRAND_ORDER = ("primary", "accent", "secondary", "success", "background", "text", "muted")


def _brand_palette(value) -> list[str]:
    """``brand_colors`` may be a list (v2) or a named mapping (v3)."""
    if isinstance(value, dict):
        out: list[str] = []
        for key in _BRAND_ORDER:
            colour = value.get(key)
            if colour:
                out.append(str(colour))
        for key, colour in value.items():
            if key not in _BRAND_ORDER and colour:
                out.append(str(colour))
        return out
    return [str(c) for c in _as_list(value)]


def _image_settings(y: dict) -> tuple[str, list[str], tuple[int, int]]:
    """Return ``(style, rules, size)`` from v3 ``image:`` or v2 flat keys."""
    image = y.get("image") if isinstance(y.get("image"), dict) else {}
    image_prompt = y.get("image_prompt") if isinstance(y.get("image_prompt"), dict) else {}

    style = str(y.get("image_style") or "")
    if not style and image:
        design = image.get("design_reference") or {}
        if isinstance(design, dict):
            style = str(design.get("style") or "")
        if not style:
            background = image.get("background") or {}
            if isinstance(background, dict):
                style = str(background.get("style") or "")

    rules: list[str] = [str(r) for r in _as_list(y.get("image_rules"))]
    for rule in _as_list(image_prompt.get("restrictions")):
        if str(rule) not in rules:
            rules.append(str(rule))
    for rule in _as_list(image.get("illustration_rules")):
        if str(rule) not in rules:
            rules.append(str(rule))
    prompt_style = image_prompt.get("style")
    if prompt_style:
        rules.insert(0, str(prompt_style).strip())

    size = y.get("image_size")
    if not (isinstance(size, (list, tuple)) and len(size) >= 2):
        width = image.get("width")
        height = image.get("height")
        size = [width or 1080, height or 1350]
    try:
        size_t = (int(size[0]), int(size[1]))
    except (TypeError, ValueError, IndexError):
        size_t = (1080, 1350)
    return style, rules, size_t


def _overlay_settings(y: dict, brand: list[str]) -> dict:
    """Normalise the overlay block so both v2 and v3 fonts/colours work."""
    overlay = dict(y.get("overlay") or {})
    image = y.get("image") if isinstance(y.get("image"), dict) else {}

    # v3 keeps separate fonts per role; the renderer needs one primary face.
    if "font" not in overlay:
        heading = image.get("heading") if isinstance(image.get("heading"), dict) else {}
        overlay["font"] = (
            overlay.get("font_heading")
            or overlay.get("font_bold")
            or overlay.get("font_regular")
            or heading.get("font")
        )
    if not overlay.get("text_color"):
        overlay["text_color"] = "#FFFFFF"
    if not overlay.get("bar_color") and brand:
        overlay["bar_color"] = brand[0]
    if "watermark" not in overlay:
        overlay["watermark"] = bool(y.get("watermark_text"))
    return overlay


def _caption_settings(y: dict) -> tuple[dict, list[str]]:
    """Return ``(caption_rules, cta_options)`` from v2 or v3 config."""
    caption = y.get("caption") if isinstance(y.get("caption"), dict) else {}
    rules = dict(y.get("caption_rules") or {})

    length = caption.get("length_words")
    if isinstance(length, dict):
        try:
            rules.setdefault("length_words", [int(length.get("min", 40)), int(length.get("max", 240))])
        except (TypeError, ValueError):
            pass
    elif isinstance(length, (list, tuple)) and len(length) >= 2:
        try:
            rules.setdefault("length_words", [int(length[0]), int(length[1])])
        except (TypeError, ValueError):
            pass

    structure = caption.get("structure")
    if structure and not rules.get("structure"):
        if isinstance(structure, (list, tuple)):
            rules["structure"] = " -> ".join(str(s) for s in structure)
        else:
            rules["structure"] = str(structure)

    if caption.get("use_emojis") is not None and "use_emojis" not in rules:
        if caption.get("use_emojis"):
            max_emojis = caption.get("max_emojis", 3)
            rules["use_emojis"] = f"max {max_emojis}"
        else:
            rules["use_emojis"] = ""

    cta_options = [str(c) for c in _as_list(y.get("cta_options") or caption.get("cta_options"))]
    return rules, cta_options


def _hashtag_settings(y: dict) -> tuple[int, list[str], str, list[str]]:
    """Return ``(count, fixed, style, suggestions)`` for v2 or v3 config."""
    hashtags = y.get("hashtags") if isinstance(y.get("hashtags"), dict) else {}
    count = hashtags.get("count", y.get("hashtags_count", 6))
    fixed = hashtags.get("fixed", y.get("fixed_hashtags"))
    suggestions = hashtags.get("suggestions", y.get("hashtag_suggestions", []))
    try:
        count_i = int(count)
    except (TypeError, ValueError):
        count_i = 6
    return (
        count_i,
        [str(t) for t in _as_list(fixed)],
        str(y.get("hashtag_style") or ""),
        [str(t) for t in _as_list(suggestions)],
    )


def _posting_settings(y: dict, default_tz: str) -> tuple[str, dict]:
    """Merge the v3 ``posting:`` block with legacy flat posting keys."""
    posting = dict(y.get("posting") or {})
    if not posting:
        for key in ("post_time", "post_times", "max_posts_per_day", "timezone", "extra_post_times"):
            if key in y:
                posting[key] = y[key]
    posting.setdefault("timezone", default_tz)
    return posting


def _post_times(y: dict, posting: dict | None = None) -> list[str]:
    """List of HH:MM times to post, from post_times (preferred) or legacy keys."""
    posting = posting or {}
    times = list(posting.get("post_times") or y.get("post_times") or [])
    if not times:
        base = posting.get("post_time", y.get("post_time", "20:00"))
        times = [str(base)] + [str(t) for t in (posting.get("extra_post_times") or y.get("extra_post_times") or [])]
    seen, out = set(), []
    for t in times:
        t = str(t).strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _normalize_v4(y: dict) -> dict:
    """Flatten the v4 master config into the keys the pipeline already reads.

    The v4 file organises everything into named sections (``brand:``,
    ``audience:``, ``quiz:``, ...). Rather than rewriting every consumer, we
    derive the legacy flat keys here. Original sections are kept in the returned
    dict so they can be exposed on ``Config`` for prompt building. Older v2/v3
    files are returned untouched.
    """
    if not isinstance(y, dict):
        return {}
    brand = y.get("brand") if isinstance(y.get("brand"), dict) else {}
    content = y.get("content") if isinstance(y.get("content"), dict) else {}
    if not brand and not content:
        return dict(y)

    n = dict(y)
    image = y.get("image") if isinstance(y.get("image"), dict) else {}
    audience = y.get("audience") if isinstance(y.get("audience"), dict) else {}
    quiz_v4 = y.get("quiz") if isinstance(y.get("quiz"), dict) else {}
    quiz_design = y.get("quiz_design") if isinstance(y.get("quiz_design"), dict) else {}
    captions = y.get("captions") if isinstance(y.get("captions"), dict) else {}
    hashtags = y.get("hashtags") if isinstance(y.get("hashtags"), dict) else {}
    hooks = y.get("hooks") if isinstance(y.get("hooks"), dict) else {}
    posting = y.get("posting") if isinstance(y.get("posting"), dict) else {}
    quality = y.get("quality") if isinstance(y.get("quality"), dict) else {}
    reels_v4 = y.get("reels") if isinstance(y.get("reels"), dict) else {}
    branding = image.get("branding") if isinstance(image.get("branding"), dict) else {}

    # -- brand / audience --------------------------------------------------
    n.setdefault("page_name", brand.get("name") or "My Page")
    n.setdefault("page_url", brand.get("page_url", ""))
    n.setdefault("tagline", brand.get("tagline") or brand.get("secondary_tagline", ""))
    n.setdefault("watermark_text", branding.get("watermark") or brand.get("watermark", ""))
    if isinstance(brand.get("colors"), dict) and "brand_colors" not in n:
        n["brand_colors"] = _brand_palette(brand["colors"])
    if isinstance(audience.get("target"), list):
        n["audience"] = ", ".join(str(t) for t in audience["target"])
    if audience.get("english_levels"):
        n["level"] = ", ".join(str(x) for x in _as_list(audience["english_levels"]))
    if audience.get("language"):
        n["language"] = audience["language"]
    if audience.get("tone"):
        n["tone"] = ", ".join(str(t) for t in _as_list(audience["tone"]))
    if audience.get("avoid"):
        n["avoid_topics"] = [str(t) for t in _as_list(audience["avoid"])]

    # -- content strategy / weekly plan -----------------------------------
    if content.get("niche"):
        n["niche"] = content["niche"]
    if content.get("pillars"):
        n["content_pillars"] = [str(p) for p in _as_list(content["pillars"])]
    week = {}
    for day, plan in (y.get("weekly_plan") or {}).items():
        plan = dict(plan) if isinstance(plan, dict) else {}
        # v4 calls the day's theme ``topic``; the planner calls it ``pillar``.
        plan.setdefault("pillar", plan.get("topic", ""))
        week[day] = plan
    if week:
        n["weekly_plan"] = week

    # -- hooks / captions / CTA --------------------------------------------
    if hooks.get("templates"):
        n["hook_patterns"] = [str(t) for t in _as_list(hooks["templates"])]
    hook_rules = [str(r) for r in _as_list(hooks.get("rules"))]
    if hooks.get("max_words"):
        hook_rules.append(f"Maximum {hooks['max_words']} words.")
    if hook_rules:
        n["hook_rules"] = hook_rules

    rules = dict(n.get("caption_rules") or {})
    word_range = captions.get("word_range") if isinstance(captions.get("word_range"), dict) else {}
    lo, hi = word_range.get("min"), word_range.get("max")
    if lo is not None and hi is not None:
        rules["length_words"] = [int(lo), int(hi)]
    if captions.get("structure"):
        structure = captions["structure"]
        rules["structure"] = (
            " -> ".join(str(s) for s in structure)
            if isinstance(structure, (list, tuple)) else str(structure)
        )
    if captions.get("tone"):
        rules["tone"] = str(captions["tone"])
    max_emojis = captions.get("emojis_max")
    if max_emojis is not None:
        rules["use_emojis"] = f"max {int(max_emojis)}" if int(max_emojis) > 0 else ""
    avoided = [str(x) for x in _as_list(captions.get("avoid"))]
    for phrase in DEFAULT_BANNED_PHRASES:
        if phrase not in [a.lower() for a in avoided]:
            avoided.append(phrase)
    if avoided:
        rules["banned_phrases"] = avoided
    if rules:
        n["caption_rules"] = rules
    if captions.get("cta"):
        n["cta_options"] = [str(c) for c in _as_list(captions["cta"])]

    # -- quiz engine -------------------------------------------------------
    quiz = dict(quiz_v4)
    reveal_on_image = quiz.get("show_correct_answer_on_image")
    if reveal_on_image is None:
        reveal_on_image = (quiz_design.get("answer_reveal") or {}).get("show_on_main_image")
    if reveal_on_image is None:
        reveal_on_image = True
    quiz["show_correct_answer"] = bool(reveal_on_image)
    if quiz:
        n["quiz"] = quiz

    fc = dict(y.get("first_comment") or {})
    if fc and "content" not in fc:
        fc["content"] = "practice_prompt" if (
            fc.get("reveal_answers", True) and quiz.get("reveal_answers_in_first_comment", True)
        ) else ""
    if fc:
        n["first_comment"] = fc

    # -- hashtags ----------------------------------------------------------
    if hashtags:
        suggestions: list[str] = [str(t) for t in _as_list(hashtags.get("general"))]
        for tags in (hashtags.get("niche") or {}).values():
            suggestions.extend(str(t) for t in _as_list(tags))
        n["hashtags_count"] = int(hashtags.get("total", n.get("hashtags_count", 6)) or 6)
        n["fixed_hashtags"] = [str(t) for t in _as_list(hashtags.get("fixed"))]
        n["hashtag_style"] = "; ".join(str(r) for r in _as_list(hashtags.get("rules")))
        n["hashtag_suggestions"] = list(dict.fromkeys(suggestions))

    # -- image / overlay ---------------------------------------------------
    dimensions = image.get("dimensions") if isinstance(image.get("dimensions"), dict) else {}
    if dimensions.get("width") and dimensions.get("height"):
        n["image_size"] = [dimensions["width"], dimensions["height"]]
    style = [str(s) for s in _as_list(image.get("style"))]
    background = image.get("background") if isinstance(image.get("background"), dict) else {}
    illustration = image.get("illustration") if isinstance(image.get("illustration"), dict) else {}
    img_rules = [str(r) for r in _as_list(image.get("image_rules"))]
    if style:
        img_rules.insert(0, "Visual style: " + ", ".join(style))
    if background:
        bg_text = "Background: " + str(background.get("style", "clean"))
        if background.get("colors"):
            bg_text += " (" + ", ".join(str(c) for c in _as_list(background["colors"])) + ")"
        img_rules.append(bg_text)
    if illustration:
        use = ", ".join(str(x) for x in _as_list(illustration.get("use")))
        avoid = ", ".join(str(x) for x in _as_list(illustration.get("avoid")))
        if use:
            img_rules.append("Illustration ideas: " + use)
        if avoid:
            img_rules.append("Avoid in the illustration: " + avoid)
    if image.get("prompt_suffix"):
        img_rules.append(str(image["prompt_suffix"]))
    if img_rules:
        n["image_rules"] = img_rules

    n["overlay_title"] = bool(n.get("overlay_title", True))
    fonts = brand.get("fonts") if isinstance(brand.get("fonts"), dict) else {}
    answer_reveal = quiz_design.get("answer_reveal") if isinstance(quiz_design.get("answer_reveal"), dict) else {}
    overlay = dict(n.get("overlay") or {})
    overlay.setdefault("text_field", "overlay_text")
    overlay.setdefault("font", fonts.get("heading"))
    overlay.setdefault("text_color", (
        (quiz_design.get("question") or {}).get("color")
        if isinstance(quiz_design.get("question"), dict) else None
    ) or (brand.get("colors") or {}).get("text") or "#FFFFFF")
    overlay.setdefault("bar_color", (brand.get("colors") or {}).get("primary", "#1877E8"))
    overlay.setdefault("bar_opacity", brand.get("watermark_opacity", 0.85))
    overlay.setdefault("watermark", bool(branding.get("visible", brand.get("watermark"))))
    overlay.setdefault("quiz_sheet", bool(
        quiz_design.get("enabled")
        and "worksheet" in str(quiz_design.get("layout", "")).lower()
    ))
    overlay.setdefault("header_text", (quiz_design.get("header") or {}).get("text", ""))
    overlay.setdefault("footer_text", (quiz_design.get("footer") or {}).get("text", ""))
    overlay.setdefault("footer_brand", (quiz_design.get("footer") or {}).get("brand", ""))
    n["overlay"] = overlay

    # -- posting / quality / reels -----------------------------------------
    if posting.get("daily_post_time"):
        n["post_time"] = posting["daily_post_time"]
        # An explicit post_times list wins; daily_post_time stays the legacy
        # single-slot fallback used by schedule-week.
        if not _as_list(posting.get("post_times")):
            n["post_times"] = [posting["daily_post_time"]]
    if posting.get("post_times"):
        n["post_times"] = [str(t) for t in _as_list(posting["post_times"])]
    for key in ("max_posts_per_day", "timezone", "publish_mode", "cleanup_after_publish"):
        if key in posting:
            n[key] = posting[key]
    n["posting"] = posting

    checks = [str(c) for c in _as_list(quality.get("checks"))]
    rejections = [str(r) for r in _as_list(quality.get("rejection_rules"))]
    if checks or rejections:
        q = dict(quality)
        q["rules"] = checks + [f"Never publish content that: {r.lower()}" for r in rejections]
        n["quality"] = q

    if reels_v4:
        voice = reels_v4.get("voice") if isinstance(reels_v4.get("voice"), dict) else {}
        video = reels_v4.get("video") if isinstance(reels_v4.get("video"), dict) else {}
        audio = reels_v4.get("audio") if isinstance(reels_v4.get("audio"), dict) else {}
        reveal = reels_v4.get("reveal") if isinstance(reels_v4.get("reveal"), dict) else {}
        reveal_mode = reveal.get("mode") not in (None, "none", "off", "single")
        rv = dict(reels_v4)
        rv.update({
            "tts_provider": voice.get("provider", rv.get("tts_provider", "gemini")),
            "tts_model": voice.get("model", rv.get("tts_model")),
            "voice": voice.get("style", rv.get("voice", "")),
            "local_voice": voice.get("fallback_voice", rv.get("local_voice", "Samantha")),
            "local_rate": voice.get("fallback_rate", rv.get("local_rate", 180)),
            "pace": voice.get("pace", rv.get("pace", "slightly slow, professional")),
            "questions_per_reel": reels_v4.get(
                "questions_per_reel", rv.get("questions_per_reel", 0)
            ),
            "fps": video.get("fps", rv.get("fps", 30)),
            "max_duration": video.get("max_duration", rv.get("max_duration", 90)),
            "background_volume": audio.get("background_volume", rv.get("background_volume", 0.0)),
            "reveal_mode": reveal_mode,
            "thinking_pause": reveal.get("thinking_pause", rv.get("thinking_pause", 4.0)),
            "answer_hold": reveal.get("answer_hold", rv.get("answer_hold", 2.5)),
            "closing_hold": reveal.get("closing_hold", rv.get("closing_hold", 3.0)),
            "fade_seconds": reveal.get("fade_seconds", rv.get("fade_seconds", 0.35)),
            "explanation_max_words": reveal.get(
                "explanation_max_words", rv.get("explanation_max_words", 18)
            ),
            "style": {
                "video": video,
                "audio": audio,
                "reveal": reveal,
                "animation": reels_v4.get("animation") or {},
                "closing": reels_v4.get("closing") or {},
                "sequence": reels_v4.get("sequence") or [],
                "production": reels_v4.get("production") or {},
                "worksheet": reels_v4.get("worksheet") or {},
            },
        })
        n["reels"] = rv
    return n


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
    raw = _load_yaml(site_dir / "config.yaml" if site_dir else CONFIG_PATH)
    y = _normalize_v4(raw)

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

    brand = _brand_palette(y.get("brand_colors"))
    image_style, image_rules, image_size = _image_settings(y)
    overlay = _overlay_settings(y, brand)
    caption_rules, cta_options = _caption_settings(y)
    hashtags_count, fixed_hashtags, hashtag_style, hashtag_suggestions = _hashtag_settings(y)

    default_tz = y.get("timezone") or _env("TIMEZONE", "Asia/Karachi") or "Asia/Karachi"
    posting = _posting_settings(y, default_tz)
    timezone = str(posting.get("timezone") or default_tz)
    post_time = str(posting.get("post_time") or y.get("post_time") or "20:00")
    extra_post_times = [
        str(t) for t in _as_list(posting.get("extra_post_times") or y.get("extra_post_times"))
    ]
    post_times = _post_times(y, posting)
    try:
        max_posts_per_day = int(posting.get("max_posts_per_day", y.get("max_posts_per_day", 1)))
    except (TypeError, ValueError):
        max_posts_per_day = 1
    try:
        max_posts_per_day = max(0, max_posts_per_day)
    except TypeError:
        max_posts_per_day = 1

    testing = dict(y.get("testing") or {})
    try:
        test_window_weeks = int(testing.get("test_window_weeks", y.get("test_window_weeks", 0)))
    except (TypeError, ValueError):
        test_window_weeks = 0

    cfg = Config(
        facebook=fb,
        llm=llm,
        image=img,
        page_name=y.get("page_name", "My Page"),
        page_url=y.get("page_url", ""),
        tagline=y.get("tagline", ""),
        brand_colors=brand,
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
        caption_rules=caption_rules,
        cta_options=cta_options,
        first_comment=dict(y.get("first_comment") or {}),
        quiz=dict(y.get("quiz") or {}),
        content_schema=dict(y.get("content_schema") or {}),
        brand_info=dict(raw.get("brand") or {}),
        audience_info=dict(raw.get("audience") or {}),
        content_objectives=[str(x) for x in _as_list((raw.get("content") or {}).get("objectives"))],
        content_originality=dict((raw.get("content") or {}).get("originality") or {}),
        hooks=dict(raw.get("hooks") or {}),
        captions_cfg=dict(raw.get("captions") or {}),
        hashtags_cfg=dict(raw.get("hashtags") or {}),
        quiz_design=dict(raw.get("quiz_design") or {}),
        engagement=dict(raw.get("engagement") or {}),
        brand_consistency=dict(raw.get("brand_consistency") or {}),
        final_goal=dict(raw.get("final_goal") or {}),
        hashtags_count=hashtags_count,
        fixed_hashtags=fixed_hashtags,
        hashtag_style=hashtag_style,
        hashtag_suggestions=hashtag_suggestions,
        image_style=image_style,
        image_rules=image_rules,
        image_prompt=dict(y.get("image_prompt") or {}),
        image_size=image_size,
        overlay_title=bool(y.get("overlay_title", False)),
        overlay=overlay,
        quality=dict(y.get("quality") or {}),
        post_time=post_time,
        extra_post_times=extra_post_times,
        post_times=post_times,
        max_posts_per_day=max_posts_per_day,
        test_window_weeks=test_window_weeks,
        timezone=timezone,
        posting=posting,
        testing=testing,
        require_image=bool(posting.get("require_image", True)),
        require_caption=bool(posting.get("require_caption", True)),
        publish_mode=str(posting.get("publish_mode", "scheduled")),
        cleanup_after_publish=bool(posting.get("cleanup_after_publish", True)),
        reels=ReelsConfig.from_dict(y.get("reels") or {}),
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
