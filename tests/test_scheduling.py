"""Tests for scheduling helpers and per-post image files."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import main as main_mod
from src import db
from src.config import Config, FacebookConfig, ImageConfig, LLMConfig
from src.content import PostContent

TZ = "Asia/Karachi"


def test_slot_ts_skips_past_slots(monkeypatch):
    class FakeDateTime:
        @staticmethod
        def now(tz):
            return datetime(2026, 10, 29, 18, 0, tzinfo=tz)

        combine = staticmethod(datetime.combine)

    monkeypatch.setattr(main_mod, "datetime", FakeDateTime)
    day = date(2026, 10, 29)

    assert main_mod.slot_ts("18:00", TZ, day) is None  # too close / passed
    assert main_mod.slot_ts("20:00", TZ, day) is not None
    assert main_mod.slot_ts("23:00", TZ, day) is not None


def test_slot_ts_uses_target_day(monkeypatch):
    class FakeDateTime:
        @staticmethod
        def now(tz):
            return datetime(2026, 10, 29, 18, 0, tzinfo=tz)

        combine = staticmethod(datetime.combine)

    monkeypatch.setattr(main_mod, "datetime", FakeDateTime)
    day = date(2026, 10, 30)
    ts = main_mod.slot_ts("08:00", TZ, day)
    assert datetime.fromtimestamp(ts, ZoneInfo(TZ)).strftime("%Y-%m-%d %H:%M") == "2026-10-30 08:00"


def test_plan_slots_rolls_early_slot_to_tomorrow(monkeypatch):
    class FakeDateTime:
        @staticmethod
        def now(tz):
            return datetime(2026, 10, 30, 9, 0, tzinfo=tz)

        combine = staticmethod(datetime.combine)
        fromtimestamp = staticmethod(datetime.fromtimestamp)

    monkeypatch.setattr(main_mod, "datetime", FakeDateTime)
    slots = main_mod.plan_slots(["08:00", "11:00"], TZ, date(2026, 10, 30), 1)
    got = [
        (datetime.fromtimestamp(ts, ZoneInfo(TZ)).strftime("%Y-%m-%d %H:%M"), d.isoformat(), i)
        for ts, d, i in slots
    ]
    assert got == [
        ("2026-10-31 08:00", "2026-10-31", 0),
        ("2026-10-30 11:00", "2026-10-30", 1),
    ]


def test_plan_slots_dedupes_rollover(monkeypatch):
    class FakeDateTime:
        @staticmethod
        def now(tz):
            return datetime(2026, 10, 30, 9, 0, tzinfo=tz)

        combine = staticmethod(datetime.combine)
        fromtimestamp = staticmethod(datetime.fromtimestamp)

    monkeypatch.setattr(main_mod, "datetime", FakeDateTime)
    slots = main_mod.plan_slots(["08:00"], TZ, date(2026, 10, 30), 2)
    assert len(slots) == 1
    assert slots[0][1].isoformat() == "2026-10-31"


def test_multiple_drafts_do_not_overwrite_images(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "posts.db")
    db.init_db()
    cfg = Config(
        facebook=FacebookConfig(),
        llm=LLMConfig(),
        image=ImageConfig(),
        page_name="Fluent Path",
        tagline="Speak English with confidence.",
        brand_colors=["#1E3A8A", "#FACC15", "#FFFFFF"],
        image_size=(1080, 1350),
        overlay={"font": "assets/fonts/AvenirNext.ttc"},
        root=tmp_path,
        database_path=tmp_path / "posts.db",
    )
    content = PostContent(
        topic="A useful lesson",
        pillar="grammar tips",
        image_prompt=" ".join(["warm"] * 45) + " no text, no watermark, no logo",
        title="A specific lesson title",
        hook="A punchy hook line.",
        caption=" ".join(["body"] * 70),
        hashtags=["#FluentPath", "#LearnEnglish"],
        cta="Save this post.",
        alt_text="A clean educational card",
        card_description="RULE: Use an before a vowel sound.\nEXAMPLE: an hour",
    )
    monkeypatch.setattr(main_mod, "generate_content", lambda cfg, **k: content)

    out_dir = tmp_path / "output"
    first = main_mod.generate_draft(cfg, 0, "2026-10-29", out_dir)
    second = main_mod.generate_draft(cfg, 0, "2026-10-29", out_dir)

    assert first["image_path"] != second["image_path"]
    assert first["image_path"].endswith("post.jpg")
    assert second["image_path"].endswith("post-2.jpg")
