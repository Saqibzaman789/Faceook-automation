"""Tests for the scrolling-worksheet reel style (no network, no ffmpeg)."""
import wave
from pathlib import Path

from src.config import Config, FacebookConfig, ImageConfig, LLMConfig, ReelsConfig
from src.reels import build_reel, parse_reel_questions
from src.worksheet_reel import (
    SimpleBackground,
    WorksheetBackground,
    build_worksheet,
    camera_y,
    make_music_track,
    plan_duration,
    scroll_plan,
    voiced_plan,
    worksheet_ffmpeg_command,
    worksheet_waypoints,
)

RECORD = {
    "series": "Grammar Challenge",
    "questions": [
        {
            "question": "Choose the correct sentence.",
            "options": ["She go to school.", "She goes to school.", "She going school."],
            "correct_option": "B",
            "explanation": "Third-person singular takes 'goes'.",
        },
        {
            "question": "Which preposition fits: 'We meet ___ Monday'?",
            "options": ["in", "at", "on"],
            "correct_option": "C",
            "explanation": "Days of the week use 'on'.",
        },
        {
            "question": "Pick the past continuous sentence.",
            "options": [
                "She was reading a book.",
                "She read a book.",
                "She is reading a book.",
            ],
            "correct_option": "A",
            "explanation": "'Was reading' is past continuous.",
        },
    ],
}


def _cfg(tmp_path, **reel_kw) -> Config:
    style = {
        "production": {"visual": "worksheet_scroll"},
        "worksheet": {"hold_seconds": 6.5, "scroll_seconds": 2.2},
    }
    kw = {"questions_per_reel": 3, "style": style}
    kw.update(reel_kw)
    return Config(
        facebook=FacebookConfig(page_id="PAGE1", page_token="TOKEN1"),
        llm=LLMConfig(),
        image=ImageConfig(),
        image_size=(1080, 1920),
        root=tmp_path,
        reels=ReelsConfig(**kw),
    )


def test_worksheet_layout_is_tall_and_ordered(tmp_path):
    cfg = _cfg(tmp_path)
    questions = parse_reel_questions(RECORD, cfg)
    ws = build_worksheet(questions, "Grammar Challenge", cfg)

    assert ws.height > 1920
    assert ws.max_scroll == ws.height - 1920
    assert len(ws.question_y) == 3
    assert ws.question_y == sorted(ws.question_y)
    assert len(ws.lines) >= 3 * 4 + 2  # title + 3 questions x (1 + 3 options) + footer
    assert ws.sheet.size == (1080, ws.height)


def test_waypoints_start_at_title_and_end_at_footer(tmp_path):
    cfg = _cfg(tmp_path)
    ws = build_worksheet(parse_reel_questions(RECORD, cfg), "Grammar Challenge", cfg)
    points = worksheet_waypoints(ws, cfg)

    assert points[0] == 0.0
    assert points[-1] == float(ws.max_scroll)
    assert all(0 <= p <= ws.max_scroll for p in points)
    assert points == sorted(points)


def test_camera_plan_is_monotonic_and_covers_the_sheet(tmp_path):
    cfg = _cfg(tmp_path)
    ws = build_worksheet(parse_reel_questions(RECORD, cfg), "Grammar Challenge", cfg)
    plan = scroll_plan(worksheet_waypoints(ws, cfg))
    total = plan_duration(plan)

    assert plan[0].kind == "write_on"
    assert total > 20  # 3 questions need real reading time
    samples = [camera_y(plan, total * i / 200) for i in range(201)]
    assert samples[0] == 0.0
    assert all(b >= a - 0.01 for a, b in zip(samples, samples[1:]))
    assert abs(samples[-1] - plan[-1].y1) < 1.0


def test_plan_shrinks_holds_to_fit_max_duration():
    plan = scroll_plan([0, 800, 1600, 2400], max_duration=20)
    assert plan_duration(plan) <= 20
    assert plan[0].kind == "write_on"


def test_music_track_has_requested_duration_and_signal(tmp_path):
    out = make_music_track(tmp_path / "music.wav", 2.0)
    with wave.open(str(out), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
        frames = wav.readframes(wav.getnframes())
    assert abs(duration - 2.0) < 0.05
    peak = max(abs(int.from_bytes(frames[i:i + 2], "little", signed=True))
               for i in range(0, len(frames), 2))
    assert peak > 1000  # not silence


def test_ffmpeg_command_reads_raw_frames_and_music(tmp_path):
    cfg = _cfg(tmp_path)
    cmd = worksheet_ffmpeg_command(tmp_path / "m.wav", tmp_path / "o.mp4", cfg, 30.0)
    assert "rawvideo" in cmd and "pipe:0" in cmd
    assert str(tmp_path / "m.wav") in cmd
    assert "-t" in cmd and "30.000" in cmd
    assert "libx264" in cmd and "aac" in cmd


def test_background_frame_is_full_size_rgb():
    bg = WorksheetBackground(1080, 1920)
    frame = bg.frame(3.5)
    assert frame.size == (1080, 1920)
    assert frame.mode == "RGB"


def test_build_reel_routes_worksheet_visual(tmp_path, monkeypatch):
    import src.worksheet_reel as wr

    cfg = _cfg(tmp_path)
    image = tmp_path / "post.jpg"
    image.write_bytes(b"fake")
    out = tmp_path / "reel.mp4"
    calls = {}

    def fake_builder(record, cfg_, out_path, audio_override=None):
        calls["record"] = record
        calls["out"] = Path(out_path)
        Path(out_path).write_bytes(b"mp4")
        return Path(out_path)

    monkeypatch.setattr(wr, "build_worksheet_reel", fake_builder)
    result = build_reel(image, RECORD, cfg, out)
    assert result == out
    assert calls["out"] == out
    assert calls["record"] is RECORD


def test_parse_count_override_uses_whole_draft(tmp_path):
    cfg = _cfg(tmp_path)  # questions_per_reel=3, but the draft list wins
    assert len(parse_reel_questions(RECORD, cfg, count=2)) == 2
    assert len(parse_reel_questions(RECORD, cfg, count=3)) == 3


def test_simple_background_is_static_and_light():
    bg = SimpleBackground(1080, 1920)
    a, b = bg.frame(0.0), bg.frame(50.0)
    assert a.size == (1080, 1920) and a.mode == "RGB"
    assert a.tobytes() == b.tobytes()
    assert sum(a.getpixel((540, 960))) / 3 > 220  # light background


def test_voiced_plan_events_match_holds():
    stops = [0.0, 700.0, 1200.0]
    plan, events = voiced_plan(
        stops, final_y=1300.0, intro_dur=2.0,
        question_durs=[6.0, 6.0, 6.0], closing_dur=3.0,
    )
    assert [idx for _start, idx in events] == [0, 1, 2, 3, 4]
    starts = [start for start, _idx in events]
    assert starts == sorted(starts)
    # every question voice starts inside a hold segment at its own stop
    for i, qstop in enumerate(stops):
        start = events[i + 1][0]
        seg = next(s for s in plan if s.start <= start < s.start + s.duration)
        assert seg.kind == "hold" and seg.y0 == qstop
    total = plan_duration(plan)
    samples = [camera_y(plan, total * i / 200) for i in range(201)]
    assert all(b >= a - 0.01 for a, b in zip(samples, samples[1:]))


def test_voiced_plan_shrinks_pause_to_fit():
    plan, _events = voiced_plan(
        [0.0, 700.0], final_y=800.0, intro_dur=2.0,
        question_durs=[6.0, 6.0], closing_dur=3.0, max_duration=25.0,
    )
    assert plan_duration(plan) <= 25.0


def test_ffmpeg_command_with_voices_delays_and_mixes(tmp_path):
    cfg = _cfg(tmp_path)
    voices = [(tmp_path / "v0.wav", 0.15), (tmp_path / "v1.wav", 4.5)]
    cmd = worksheet_ffmpeg_command(
        tmp_path / "m.wav", tmp_path / "o.mp4", cfg, 30.0,
        voices=voices, music_volume=0.14,
    )
    assert str(tmp_path / "v0.wav") in cmd and str(tmp_path / "v1.wav") in cmd
    joined = " ".join(cmd)
    assert "adelay=150|150" in joined and "adelay=4500|4500" in joined
    assert "amix=inputs=3" in joined and "normalize=0" in joined
    assert "volume=0.140" in joined