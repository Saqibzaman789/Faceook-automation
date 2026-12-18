"""Tests for the v4 master config (nested sections -> pipeline settings)."""
from datetime import date, datetime, timedelta

from src.config import load
from src.content import QuizQuestion, _dedupe_settings, _quiz_answer_key


def test_v4_nested_sections_are_applied():
    cfg = load()

    assert cfg.page_name == "Fluent Path"
    assert cfg.brand_info["name"] == cfg.page_name
    assert "Pakistani students" in cfg.audience
    assert "A1" in cfg.level
    assert "Synonyms Quiz" in cfg.content_pillars
    assert cfg.content_objectives and cfg.content_originality
    assert cfg.final_goal["brand_message"]
    assert cfg.engagement["strategies"]


def test_v4_weekly_plan_topic_and_quiz_formats():
    cfg = load()
    saturday = date(2026, 11, 21).toordinal()  # a Saturday

    assert cfg.plan_for_day(saturday) == ("Complete the Sentence", "fill_blank")
    assert cfg.series_for("Complete the Sentence") == "Complete the Sentence"
    for name in ("fill_blank", "multiple_choice", "grammar_quiz", "sentence_correction"):
        assert cfg.is_quiz_format(name), name
    assert not cfg.show_quiz_answers()  # answers belong in the first comment
    assert cfg.first_comment["enabled"]
    assert cfg.first_comment["content"] == "practice_prompt"


def test_v4_quiz_answer_key_has_explanations():
    cfg = load()
    questions = [
        QuizQuestion(
            question="Choose the synonym of 'happy'.",
            options=["sad", "joyful", "angry"],
            correct_option="B",
            explanation="Joyful means happy.",
        )
    ]
    key = _quiz_answer_key(questions, cfg)
    assert "1. B. joyful" in key
    assert "Joyful means happy." in key


def test_v4_hooks_captions_hashtags_and_quality():
    cfg = load()

    assert cfg.caption_word_range() == (30, 80)
    assert "12" in " ".join(cfg.hook_rules)
    assert cfg.hook_patterns and cfg.cta_options
    assert cfg.banned_phrases()  # captions.avoid + safe defaults
    assert cfg.hashtags_count == 5 and "#FluentPath" in cfg.fixed_hashtags
    assert "#LearnEnglish" in cfg.hashtag_suggestions
    assert cfg.quality["self_review"] and cfg.quality["max_regenerations"] == 5
    assert cfg.quality["rules"]  # checks + rejection rules


def test_v4_image_quiz_design_and_reels():
    cfg = load()

    assert cfg.image_size == (1080, 1920)
    assert cfg.overlay["quiz_sheet"]
    assert cfg.overlay["header_text"] == "DAILY ENGLISH CHALLENGE"
    assert cfg.overlay["footer_text"] == "Comment Your Answer!"
    assert cfg.overlay["watermark"]

    reels = cfg.reels
    assert reels.enabled and reels.mode == "reel_only"
    assert reels.tts_provider == "gemini"
    assert reels.tts_model == "gemini-3.8-flash-tts"
    assert reels.local_voice == "Samantha" and reels.local_rate == 180
    assert reels.pace == "slightly slow, professional"
    assert reels.questions_per_reel == 5
    assert reels.reveal_mode and reels.thinking_pause == 4.0
    assert reels.max_duration == 90 and reels.fps == 30
    assert reels.style["animation"]["question"] == "fade_up"


def test_v4_posting_settings():
    cfg = load()

    assert cfg.post_times == ["08:00", "14:00", "20:00"]
    assert cfg.max_posts_per_day == 3
    assert cfg.posting_times() == ["08:00", "14:00", "20:00"]
    assert cfg.timezone == "Asia/Karachi"
    assert cfg.publish_mode == "scheduled"


def test_v4_randomization_animation_and_history_window():
    cfg = load()

    assert cfg.quiz["randomize_questions"] and cfg.quiz["randomize_options"]
    assert cfg.reels.style["animation"]["transition"] == "crossfade"
    assert cfg.reels.style["animation"]["question"] == "fade_up"
    assert cfg.reels.style["closing"]["text"] == "Practice English Every Day!"
    production = cfg.reels.style["production"]
    assert production["visual"] == "worksheet_scroll"
    assert cfg.reels.style["worksheet"]["hold_seconds"] == 6.5
    assert production["reveal_chime"] and production["voice_enhance"]
    assert production["ken_burns"] == "alternating"
    assert production["intro_card"] and production["score_card"]
    assert _dedupe_settings(cfg) == (90, 640)


def test_config_yaml_has_no_duplicate_keys():
    """PyYAML silently keeps the last duplicate key; catch that at any depth."""
    from pathlib import Path

    from yaml import MappingNode, ScalarNode, compose

    config_path = Path(__file__).resolve().parents[1] / "config.yaml"
    duplicates: list[str] = []

    def walk(node, path: str = "") -> None:
        if isinstance(node, MappingNode):
            seen: set[str] = set()
            for key_node, value_node in node.value:
                key = key_node.value if isinstance(key_node, ScalarNode) else "<complex>"
                full = f"{path}.{key}" if path else key
                if key in seen:
                    duplicates.append(full)
                seen.add(key)
                walk(value_node, full)
        elif hasattr(node, "value") and isinstance(node.value, list):
            for child in node.value:
                walk(child, path)

    walk(compose(config_path.read_text(encoding="utf-8")))
    assert duplicates == []


def test_recent_helpers_respect_history_days(tmp_path, monkeypatch):
    import src.db as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "posts.db")
    old = (datetime.now() - timedelta(days=200)).date().isoformat()
    today = datetime.now().date().isoformat()
    db.insert_post(post_date=old, topic="very old topic", pillar="x")
    db.insert_post(post_date=today, topic="fresh topic", pillar="x")

    assert db.recent_topics(10, since_days=30) == ["fresh topic"]
    assert set(db.recent_topics(10)) == {"very old topic", "fresh topic"}
