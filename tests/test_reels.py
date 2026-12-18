"""Tests for the narrated-reel pipeline (no network, no ffmpeg needed)."""
from pathlib import Path

from PIL import Image

from src.config import Config, FacebookConfig, ImageConfig, LLMConfig, ReelsConfig
from src.facebook import FacebookClient
from src.reel_visual import blank_segments
from src.reels import (
    ReelError, _clean, _fit_timing, answer_script, ffmpeg_command,
    parse_reel_questions, closing_script, make_chime_track, make_silence,
    question_script, reveal_ffmpeg_command, trim_explanation, tts_prompt,
    voice_script,
)

CARD = """QUESTION 1: What does arrive mean?
A: To reach a place
B: To leave a place
C: To buy something
QUESTION 2: What does bright mean?
A: Very dark
B: Full of light
C: Very tired
ANSWER: 1-A, 2-B
"""


def _cfg(tmp_path, **reel_kw) -> Config:
    return Config(
        facebook=FacebookConfig(page_id="PAGE1", page_token="TOKEN1"),
        llm=LLMConfig(),
        image=ImageConfig(),
        image_size=(1080, 1920),
        root=tmp_path,
        reels=ReelsConfig(**reel_kw),
    )


def test_voice_script_uses_actual_quiz_text(tmp_path):
    cfg = _cfg(tmp_path)
    script = voice_script({"card_description": CARD}, cfg)
    assert "Question 1" in script
    assert "To reach a place" in script
    assert "correct answers are: 1 a, 2 b" in script.lower()
    assert "#" not in script


def test_voice_script_falls_back_to_caption(tmp_path):
    cfg = _cfg(tmp_path)
    script = voice_script({"caption": "Learn five new words today #English", "hook": "Quick quiz"}, cfg)
    assert "Quick quiz" in script
    assert "#English" not in script


def test_blank_markers_are_spoken_but_drawn_as_lines(tmp_path):
    assert _clean("I ___ to school") == "I blank to school"
    assert _clean("Pick [blank] answer") == "Pick blank answer"
    assert blank_segments("I ___ to school") == [
        (False, "I "), (True, "________"), (False, " to school"),
    ]


def test_tts_prompt_uses_slow_professional_pace(tmp_path):
    cfg = _cfg(tmp_path, pace="slightly slow, professional", voice="English female")
    prompt = tts_prompt("Question one.", cfg)
    assert "slightly slow, professional" in prompt
    assert "English female" in prompt
    assert "Question one." in prompt
    assert "steady friendly pace" not in prompt


def test_ffmpeg_command_is_vertical_and_mixes_background(tmp_path):
    cfg = _cfg(tmp_path, background_volume=0.12, fps=30)
    cmd = ffmpeg_command(tmp_path / "post.jpg", tmp_path / "v.wav", tmp_path / "r.mp4", cfg, 20.0,
                         tmp_path / "islamic.m4a")
    joined = " ".join(cmd)
    assert "-loop" in cmd and "1" in cmd
    assert "1080x1920" in joined
    assert "amix=inputs=2" in joined
    assert "volume=0.120" in joined
    assert "-stream_loop" in cmd
    assert cmd[cmd.index("-ar") + 1] == "48000"


def test_ffmpeg_command_voice_only(tmp_path):
    cfg = _cfg(tmp_path)
    cmd = ffmpeg_command(tmp_path / "p.jpg", tmp_path / "v.wav", tmp_path / "r.mp4", cfg, 10.0)
    joined = " ".join(cmd)
    assert "amix" not in joined
    assert "-stream_loop" not in cmd


class FakeResponse:
    def __init__(self, payload=None, status_code=200):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = str(payload)

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, transfer_payload):
        self.transfer_payload = transfer_payload
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        if "rupload.facebook.com" in url:
            return FakeResponse(self.transfer_payload)
        return FakeResponse({"success": True})


def test_publish_reel_uses_three_phase_flow(tmp_path):
    cfg = _cfg(tmp_path)
    video = tmp_path / "reel.mp4"
    video.write_bytes(b"fake mp4")
    session = FakeSession({"success": True})
    fb = FacebookClient(cfg, session=session)

    # Graph calls go through _post -> session.post as well.
    fb._post = lambda url, **kw: (
        {"video_id": "VID1", "upload_url": "https://rupload.facebook.com/video-upload/VID1"}
        if kw.get("data", {}).get("upload_phase") == "start"
        else {"success": True}
    )

    result = fb.publish_reel(video, description="Quiz #1", title="Daily Quiz")
    assert result["video_id"] == "VID1"
    upload_url, upload_kw = session.calls[0]
    assert upload_url.endswith("/v23.0/VID1")
    assert upload_kw["headers"]["Authorization"] == "OAuth TOKEN1"
    assert upload_kw["headers"]["file_size"] == str(video.stat().st_size)


QUESTIONS = [
    {
        "question": "Which spelling is correct?",
        "options": ["definetly", "definitely", "definitly"],
        "correct_option": "B",
        "correct_answer": "definitely",
        "explanation": "The word definitely contains the letters finite in the middle.",
    },
    {
        "question": "Choose the correct word for to grow bigger.",
        "options": ["groww", "grow", "grouw"],
        "correct_option": "2",
        "correct_answer": "grow",
        "explanation": "Grow is spelled with one w at the end.",
    },
    {
        "question": "Which word means to make smaller?",
        "options": ["decrease", "decrese", "decrize"],
        "correct_option": "A) decrease",
        "correct_answer": "decrease",
        "explanation": "Decrease has two e sounds and ends with ease.",
    },
    {
        "question": "Pick the correct word for a formal talk.",
        "options": ["intervue", "interveiw", "interview"],
        "correct_option": "C",
        "correct_answer": "interview",
        "explanation": "Interview is spelled with view at the end.",
    },
    {
        "question": "Which word needs attention?",
        "options": ["importent", "important", "importantt"],
        "correct_option": "B",
        "correct_answer": "important",
        "explanation": "Important ends with ant, not ent.",
    },
]


def test_parse_reel_questions_normalises_data(tmp_path):
    cfg = _cfg(tmp_path)
    qs = parse_reel_questions({"questions": QUESTIONS}, cfg)
    assert len(qs) == 5
    assert qs[0].correct == "B" and qs[0].correct_text == "definitely"
    assert qs[1].correct == "B"  # numeric correct_option
    assert qs[2].correct == "A"  # "A) decrease"
    assert question_script(qs[0]).startswith("Question 1. Which spelling is correct?")
    assert "Option C. definitly." in question_script(qs[0])
    assert answer_script(qs[0]).startswith("The correct answer is B, definitely.")


def test_reel_question_limit_overrides_global(tmp_path):
    cfg = _cfg(tmp_path, questions_per_reel=3)
    qs = parse_reel_questions({"questions": QUESTIONS}, cfg)
    assert [q.number for q in qs] == [1, 2, 3]


def test_parse_reel_questions_fails_on_missing_explanation(tmp_path):
    cfg = _cfg(tmp_path)
    broken = [dict(q) for q in QUESTIONS]
    broken[3] = dict(broken[3], explanation="")
    try:
        parse_reel_questions({"questions": broken}, cfg)
    except ReelError as e:
        assert "Question 4 has no explanation" in str(e)
    else:
        raise AssertionError("missing explanation must fail clearly")


def test_parse_reel_questions_fails_without_structured_data(tmp_path):
    cfg = _cfg(tmp_path)
    try:
        parse_reel_questions({"card_description": "QUESTION 1: ..."}, cfg)
    except ReelError as e:
        assert "Structured quiz" in str(e)
    else:
        raise AssertionError("legacy card text must fail clearly")


def test_trim_explanation_keeps_meaning(tmp_path):
    assert trim_explanation("one two three four", 2) == "one two."
    assert trim_explanation("one two", 5) == "one two"


def test_fit_timing_shortens_pauses_before_trimming(tmp_path):
    cfg = _cfg(tmp_path)
    questions = parse_reel_questions({"questions": QUESTIONS}, cfg)
    voices = [5.0] * (len(questions) * 2 + 1)
    p, h, ch, total = _fit_timing(questions, voices, 4.0, 2.5, 3.0, 90.0)
    assert total <= 90.0
    assert p < 4.0 or h < 2.5


def test_reveal_ffmpeg_command_concatenates_11_segments(tmp_path):
    cfg = _cfg(tmp_path)
    frames = [tmp_path / f"f{i}.jpg" for i in range(11)]
    voices = [tmp_path / f"v{i}.wav" for i in range(11)]
    durations = [12.5] * 11
    cmd = reveal_ffmpeg_command(frames, voices, durations, durations, cfg, tmp_path / "r.mp4")
    graph = " ".join(cmd)
    assert "concat=n=11:v=1:a=1" in graph
    assert graph.count("-loop 1") == 11
    assert "1080x1920" in graph
    assert "apad=pad_dur=" in graph
    assert cmd[cmd.index("-ar") + 1] == "48000"


def test_reel_animation_and_closing_text_are_applied(tmp_path):
    cfg = _cfg(tmp_path, style={
        "animation": {"transition": "cut", "question": "fade_up", "options": "pop"},
        "closing": {"text": "Practice English Every Day!", "subtext": "Follow Fluent Path."},
    })
    frames = [tmp_path / f"f{i}.jpg" for i in range(3)]
    voices = [tmp_path / f"v{i}.wav" for i in range(3)]
    durations = [5.0] * 3

    cut = reveal_ffmpeg_command(
        frames, voices, durations, durations, cfg, tmp_path / "cut.mp4",
        kinds=["question", "answer", "closing"],
    )
    graph = " ".join(cut)
    assert "fade=t=in" not in graph  # transition: cut
    assert "1-min(on/" in graph  # question: fade_up

    cfg.reels.style["animation"]["transition"] = "crossfade"
    cross = reveal_ffmpeg_command(
        frames, voices, durations, durations, cfg, tmp_path / "cross.mp4",
        kinds=["question", "answer", "closing"],
    )
    assert "fade=t=in" in " ".join(cross)

    script = closing_script({"cta": "Try all five questions!"}, cfg)
    assert script.startswith("Practice English Every Day!")
    assert "Follow Fluent Path" in script


def test_module_logs_reach_the_shared_logger():
    import logging

    from src.logger import get_logger

    log = get_logger("reels")
    assert log.name == "fb-autopost.reels"

    seen: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())

    handler = Capture()
    parent = logging.getLogger("fb-autopost")
    parent.addHandler(handler)
    try:
        log.warning("reel-visibility-test")
    finally:
        parent.removeHandler(handler)
    assert "reel-visibility-test" in seen


def test_chime_track_places_dings_at_answer_starts(tmp_path):
    import wave

    track = make_chime_track(tmp_path / "chime.wav", [3.0, 8.0], total=12.0)
    with wave.open(str(track), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 24000
        raw = wav.readframes(wav.getnframes())

    # 16-bit little-endian samples: silent stretches stay zero, dings do not.
    def loud(second: float) -> bool:
        start = int(second * 24000) * 2
        return any(raw[start:start + 400])

    assert loud(3.0) and loud(8.0)
    assert not loud(0.5) and not loud(6.0) and not loud(11.0)


def test_reveal_ffmpeg_command_adds_chime_and_voice_polish(tmp_path):
    cfg = _cfg(tmp_path, style={
        "production": {"voice_enhance": True, "ken_burns": "alternating", "reveal_chime": True},
    })
    frames = [tmp_path / f"f{i}.jpg" for i in range(3)]
    voices = [tmp_path / f"v{i}.wav" for i in range(3)]
    chime = tmp_path / "chime.wav"
    durations = [5.0] * 3

    cmd = reveal_ffmpeg_command(
        frames, voices, durations, durations, cfg, tmp_path / "r.mp4",
        kinds=["question", "answer", "closing"], chime=chime,
    )
    graph = " ".join(cmd)
    assert str(chime) in cmd
    assert "[amixed][chimebed]amix=inputs=2" in graph
    assert "highpass=f=80" in graph
    assert "acompressor=threshold=-20dB" in graph
    assert "iw*0.05" in graph  # alternating Ken Burns drift

    # Without a chime, no extra input/filter is added.
    plain = " ".join(reveal_ffmpeg_command(frames, voices, durations, durations, cfg,
                                           tmp_path / "p.mp4"))
    assert "chimebed" not in plain
    assert "amix=inputs=2" not in plain

    # voice_enhance: false keeps the original plain-limiter chain.
    cfg.reels.style["production"]["voice_enhance"] = False
    limited = " ".join(reveal_ffmpeg_command(frames, voices, durations, durations, cfg,
                                             tmp_path / "l.mp4"))
    assert "[amixed]alimiter=limit=0.95[a]" in limited
    assert "highpass" not in limited


def test_build_reveal_reel_includes_cards_and_respects_limit(tmp_path, monkeypatch):
    import src.reels as reels

    cfg = _cfg(tmp_path, max_duration=30.0)
    captured: dict = {}

    monkeypatch.setattr(
        reels, "synthesize_voice",
        lambda script, path, c: make_silence(path, 1.0),
    )

    def fake_frame(path, c, **kw):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8)).save(path, "JPEG")
        return path

    import src.overlay as overlay

    monkeypatch.setattr(overlay, "quiz_reel_frame", fake_frame)

    def fake_cmd(frames, voices, voice_durations, segment_durations, c, out,
                 kinds=None, chime=None):
        captured["kinds"] = list(kinds or [])
        captured["total"] = sum(segment_durations)
        return ["true"]

    monkeypatch.setattr(reels, "reveal_ffmpeg_command", fake_cmd)

    class Done:
        returncode = 0
        stderr = ""

    monkeypatch.setattr(reels.subprocess, "run", lambda *a, **k: Done())

    reels.build_reveal_reel(
        tmp_path / "post.jpg",
        {"questions": QUESTIONS, "cta": "Comment below."},
        cfg,
        tmp_path / "r.mp4",
    )

    assert captured["kinds"][0] == "intro"
    assert captured["kinds"][-1] == "closing"
    assert captured["kinds"].count("question") == 5
    assert captured["kinds"].count("answer") == 5
    assert "score" in captured["kinds"]
    assert len(captured["kinds"]) == 13
    assert captured["total"] <= 30.0


def test_cinematic_frames_render(tmp_path):
    from PIL import Image

    from src.overlay import quiz_reel_frame

    cfg = _cfg(tmp_path)
    questions = parse_reel_questions({"questions": QUESTIONS}, cfg)
    q = questions[0]

    blank = dict(q.__dict__)
    blank["question"] = "Fill in the blank: I ___ to school every day."
    blank["options"] = [("A", "go"), ("B", "goes"), ("C", "going")]

    paths = [
        quiz_reel_frame(tmp_path / "q.jpg", cfg, question=q.__dict__, position=1, total=5),
        quiz_reel_frame(tmp_path / "a.jpg", cfg, question=q.__dict__, reveal=True,
                        position=1, total=5),
        quiz_reel_frame(tmp_path / "b.jpg", cfg, question=blank, position=1, total=5),
        quiz_reel_frame(tmp_path / "c.jpg", cfg, closing=True, cta="Comment below.",
                        position=5, total=5),
        quiz_reel_frame(tmp_path / "i.jpg", cfg, intro=True, position=1, total=5),
        quiz_reel_frame(tmp_path / "s.jpg", cfg, score=True, cta="Comment your score.",
                        position=5, total=5),
    ]
    for path in paths:
        assert path.exists() and path.stat().st_size > 10_000
        with Image.open(path) as image:
            assert image.size == (1080, 1920)
            assert image.format == "JPEG"


def test_cleanup_removes_reel_video(tmp_path):
    from main import cleanup_published_files

    cfg = _cfg(tmp_path)
    out = tmp_path / "output" / "2026-11-20"
    out.mkdir(parents=True)
    image = out / "post.jpg"
    Image.new("RGB", (4, 4)).save(image, "JPEG")
    reel = out / "reel-7.mp4"
    reel.write_bytes(b"x")
    meta = out / "post-7.json"
    meta.write_text("{}")

    removed = cleanup_published_files(cfg, {"id": 7, "image_path": str(image)})
    assert removed == 3
    assert not image.exists() and not reel.exists() and not meta.exists()
