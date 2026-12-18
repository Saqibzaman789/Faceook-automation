"""Tests for the v2 config features (weekly_plan, series, overlay, first_comment)."""
from datetime import date

from src.config import Config, FacebookConfig, ImageConfig, LLMConfig
from src.content import PostContent, _finalize_hashtags, build_fb_message
from src.overlay import _color, _opacity


def make_cfg(**over) -> Config:
    cfg = Config(facebook=FacebookConfig(), llm=LLMConfig(), image=ImageConfig())
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


def _content(**over) -> PostContent:
    base = {
        "topic": "Stop saying I am agree",
        "pillar": "common mistakes",
        "image_prompt": " ".join(["classroom"] * 40) + " no text, no watermark, no logo",
        "title": "Say It Right",
        "hook": "Stop saying 'I am agree'.",
        "caption": " ".join(["word"] * 70),
        "hashtags": ["#LearnEnglish", "#Grammar"],
        "cta": "Write your own example below.",
        "alt_text": "A flat classroom illustration",
    }
    base.update(over)
    return PostContent(**base)


def test_plan_for_day_uses_weekly_plan():
    cfg = make_cfg(
        content_pillars=["daily"],
        weekly_plan={"monday": {"pillar": "common mistakes", "format": "wrong_vs_right"}},
    )
    monday = date(2026, 10, 12).toordinal()  # a Monday
    assert cfg.plan_for_day(monday) == ("common mistakes", "wrong_vs_right")


def test_plan_for_day_falls_back_to_rotation_without_weekly_plan():
    cfg = make_cfg(content_pillars=["a", "b", "c"])
    assert cfg.plan_for_day(0) == ("a", None)
    assert cfg.plan_for_day(1) == ("b", None)


def test_series_and_format_structure():
    cfg = make_cfg(
        series={"common mistakes": "Say It Right"},
        formats={"wrong_vs_right": {"structure": "show correct vs wrong"}},
    )
    assert cfg.series_for("common mistakes") == "Say It Right"
    assert cfg.format_structure("wrong_vs_right") == "show correct vs wrong"


def test_finalize_hashtags_puts_fixed_first_and_caps_count():
    cfg = make_cfg(hashtags_count=3, fixed_hashtags=["#FluentPath"])
    tags = _finalize_hashtags(["#LearnEnglish", "#Grammar", "#Extra"], cfg)
    assert tags[0] == "#FluentPath"
    assert len(tags) == 3


def test_first_comment_uses_practice_prompt_when_enabled():
    cfg = make_cfg(first_comment={"enabled": True, "content": "practice_prompt"})
    out = build_fb_message(_content(practice_prompt="Your turn: make a sentence."), cfg)
    assert out.first_comment == "Your turn: make a sentence."
    assert "#LearnEnglish" in out.message  # hashtags stay in the caption


def test_first_comment_falls_back_to_hashtags_toggle():
    cfg = make_cfg(hashtags_in_comment=True)
    out = build_fb_message(_content(), cfg)
    assert out.first_comment == "#LearnEnglish #Grammar"


def test_caption_word_range_from_rules():
    cfg = make_cfg(caption_rules={"length_words": [50, 140]})
    assert cfg.caption_word_range() == (50, 140)
    assert make_cfg().caption_word_range() == (40, 240)


def test_overlay_color_and_opacity_parsing():
    assert _color("#1E3A8A", (0, 0, 0)) == (30, 58, 138)
    assert _color(None, (1, 2, 3)) == (1, 2, 3)
    assert _opacity(0.80, 150) == 204  # fraction -> 0-255
    assert _opacity(120, 150) == 120  # already 0-255
    assert _opacity("bad", 150) == 150


def test_config_yaml_loads_all_sections():
    from src.config import load

    cfg = load()
    assert cfg.series and cfg.weekly_plan and cfg.formats
    assert cfg.overlay.get("text_field") == "overlay_text"
    assert isinstance(cfg.first_comment.get("enabled"), bool) and cfg.first_comment.get("content")
    # Nested v3/v4 sections are normalised into the flat settings the app uses.
    assert cfg.quiz.get("questions_per_post") == 5
    assert cfg.quiz_option_labels() == ["A", "B", "C"]
    assert cfg.post_times and cfg.max_posts_per_day >= len(cfg.post_times)
    assert cfg.posting_times() == cfg.post_times[: cfg.max_posts_per_day]
    assert cfg.image_size == (1080, 1920)
    assert cfg.brand_colors[0].startswith("#")
    assert cfg.hashtags_count > 0 and "#FluentPath" in cfg.fixed_hashtags
    assert cfg.cta_options
    assert cfg.caption_word_range() == (30, 80)
