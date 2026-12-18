"""Turn a quiz post into a narrated 9:16 Facebook Reel.

Pipeline
--------
1. ``voice_script`` turns the *actual* quiz card text into a short narration.
2. ``synthesize_voice`` renders it with Gemini TTS (calm English female).
3. ``build_reel`` makes a slow-zoom video from the quiz image and mixes the
   optional local Islamic audio underneath at a low volume.
4. ``FacebookClient.publish_reel`` (facebook.py) uploads it via the Reels API.

No network calls happen in the pure helpers, so they are easy to unit test.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, replace
from pathlib import Path

from .config import Config
from .logger import get_logger

log = get_logger("reels")

# Once Gemini's daily TTS quota is hit, the rest of this process uses the local
# voice so a reel never ends up with mixed narrators.
_tts_fallback: str | None = None


class ReelError(RuntimeError):
    """Raised when the reel cannot be built without inventing quiz data."""


@dataclass(frozen=True)
class ReelQuestion:
    """Normalised quiz question used by the per-question reveal renderer."""

    number: int
    question: str
    options: list[tuple[str, str]]
    correct: str
    correct_text: str
    explanation: str

_MAX_SCRIPT_CHARS = 1200


# --------------------------------------------------------------------------- #
# Text -> narration script
# --------------------------------------------------------------------------- #
_BLANK_SPEECH_RE = re.compile(
    r"(?:_{2,}|\[\s*blank\s*\]|\(\s*blank\s*\)|\bblanks?\b)", re.I
)


def _clean(text: str) -> str:
    """Clean text for narration; blanks are spoken as the word 'blank'."""
    text = _BLANK_SPEECH_RE.sub(" blank ", str(text or ""))
    text = re.sub(r"#\w+", " ", text)
    text = re.sub(r"[*_`>|]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" \n-–—:.")


def _visual_clean(text: str) -> str:
    """Clean text for on-screen rendering while preserving fill-in blanks."""
    text = re.sub(r"[*`>|]+", " ", str(text or ""))
    text = re.sub(r"\s+", " ", text)
    return text.strip(" \n-–—:.")


def voice_script(record: dict, cfg: Config) -> str:
    """Build a natural narration from the quiz card (not a generic blurb)."""
    description = (
        record.get("card_description")
        or record.get("caption")
        or record.get("hook")
        or ""
    )
    try:
        from .overlay import _parse_quiz_sheet

        questions, answers = _parse_quiz_sheet(description)
    except Exception:  # pragma: no cover - defensive
        questions, answers = [], {}

    if len(questions) >= 2:
        parts = ["Here is today's English quiz. Listen carefully, then choose your answers."]
        for q in questions:
            question_text = _clean(q["question"])
            if question_text and question_text[-1] not in "?.!":
                question_text += "?"
            parts.append(f"Question {q['n']}. {question_text}")
            for label, option in q["options"]:
                parts.append(f"Option {label}. {_clean(option)}.")
        if answers:
            key = ", ".join(f"{n} {label}" for n, label in sorted(answers.items()))
            parts.append(f"The correct answers are: {key}.")
            parts.append("How many did you get right? Tell me in the comments.")
        script = " ".join(parts)
    else:
        caption = _clean(record.get("caption") or "")
        hook = _clean(record.get("hook") or "")
        script = " ".join(x for x in (hook, caption) if x) or "Today's English challenge."

    if len(script) > _MAX_SCRIPT_CHARS:
        script = script[:_MAX_SCRIPT_CHARS].rsplit(" ", 1)[0] + "."
    return script


def load_record(row: dict) -> dict:
    """Prefer the saved draft JSON (has card_description); fall back to the DB row."""
    image = row.get("image_path")
    if image:
        candidate = Path(image).parent / f"post-{row.get('id')}.json"
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged = dict(row)
                merged.update(data)
                return merged
        except (OSError, ValueError):
            pass
    return dict(row)


# --------------------------------------------------------------------------- #
# Structured quiz data (single source of truth for the reel)
# --------------------------------------------------------------------------- #
def _resolve_label(question: dict, options: list[tuple[str, str]], labels: list[str]) -> str:
    """Resolve A/B/C from ``correct_option`` / ``correct_answer`` without guessing."""
    raw = str(question.get("correct_option") or "").strip()
    match = re.match(r"^([A-Ha-h])\s*[\).:.\-–]\s*(.*)$", raw)
    if match:
        label = match.group(1).upper()
        value = _clean(match.group(2))
        if label in labels and (not value or any(t.lower() == value.lower() for _, t in options)):
            return label
        if value:
            for opt_label, text in options:
                if text.lower() == value.lower():
                    return opt_label
    upper = raw.upper()
    if upper in labels:
        return upper
    if upper.isdigit():
        idx = int(upper) - 1
        if 0 <= idx < len(labels):
            return labels[idx]
    answer = _clean(question.get("correct_answer") or "").lower()
    if answer:
        for label, text in options:
            if text.lower() == answer:
                return label
        for label, text in options:
            if answer in text.lower():
                return label
    return ""


def parse_reel_questions(
    record: dict, cfg: Config, count: int | None = None
) -> list[ReelQuestion]:
    """Validate the structured questions and return reel-ready items.

    Missing/invalid fields are errors: the spec forbids inventing answers.
    ``count`` overrides how many questions to use (the worksheet style shows
    the whole draft list).
    """
    raw = record.get("questions")
    if not isinstance(raw, list) or not raw:
        raise ReelError(
            "Structured quiz `questions` are missing from this draft. "
            "Regenerate the draft so the reel can show and speak each answer."
        )
    labels = [str(x) for x in cfg.quiz_option_labels()]
    reels_cfg = getattr(cfg, "reels", None)
    needed = int(count) if count else (
        int(getattr(reels_cfg, "questions_per_reel", 0) or 0) or cfg.quiz_questions_per_post()
    )
    option_count = cfg.quiz_options_per_question()
    if len(raw) < needed:
        raise ReelError(f"Need {needed} questions for the reel, got {len(raw)}")

    result: list[ReelQuestion] = []
    for index, item in enumerate(raw[:needed], start=1):
        if not isinstance(item, dict):
            raise ReelError(f"Question {index} is not an object")
        options: list[tuple[str, str]] = []
        for label, value in zip(labels, item.get("options") or []):
            text = _visual_clean(value)
            if text:
                options.append((label, text))
        if len(options) < option_count:
            raise ReelError(
                f"Question {index} must have {option_count} non-empty options (got {len(options)})"
            )
        options = options[:option_count]
        correct = _resolve_label(item, options, labels)
        if not correct:
            raise ReelError(f"Question {index} has no usable correct answer (A/B/C)")
        correct_text = dict(options)[correct]
        explanation = _clean(item.get("explanation") or "")
        if not explanation:
            raise ReelError(
                f"Question {index} has no explanation; refusing to invent one for the reel"
            )
        question_text = re.sub(
            r"^question\s*\d+\s*[:.\-–]\s*", "",
            _visual_clean(item.get("question") or ""), flags=re.I,
        )
        if not question_text:
            raise ReelError(f"Question {index} has no question text")
        result.append(
            ReelQuestion(
                number=index, question=question_text, options=options, correct=correct,
                correct_text=correct_text, explanation=explanation,
            )
        )
    return result


def trim_explanation(explanation: str, max_words: int) -> str:
    """Shorten an explanation without changing its meaning or inventing facts."""
    words = explanation.split()
    if len(words) <= max_words:
        return explanation
    return " ".join(words[:max_words]).rstrip(" ,;:-") + "."


def question_script(q: ReelQuestion) -> str:
    text = _clean(q.question)
    if text[-1:] not in "?.!":
        text += "?"
    parts = [f"Question {q.number}. {text}"]
    for label, option in q.options:
        parts.append(f"Option {label}. {_clean(option)}.")
    return " ".join(parts)


def answer_script(q: ReelQuestion) -> str:
    return (
        f"The correct answer is {q.correct}, {_clean(q.correct_text)}. "
        f"Here's why: {_clean(q.explanation)}"
    )


def _style_block(cfg: Config, name: str) -> dict:
    """Read a nested ``reels.<name>`` style block from the v4 config."""
    reels = getattr(cfg, "reels", None)
    style = dict(getattr(reels, "style", {}) or {})
    block = style.get(name)
    return dict(block) if isinstance(block, dict) else {}


def closing_script(record: dict, cfg: Config) -> str:
    cta = _clean(record.get("cta") or "")
    if not cta:
        options = [str(x) for x in ((getattr(cfg, "cta_options", None) or []))]
        cta = _clean(options[0]) if options else ""
    closing = _style_block(cfg, "closing")
    headline = _clean(closing.get("text") or "")
    subtext = _clean(closing.get("subtext") or "")
    if headline:
        return " ".join(part for part in (headline, subtext or cta) if part)
    return cta or "Follow and save for more daily English quizzes."


# --------------------------------------------------------------------------- #
# Gemini TTS
# --------------------------------------------------------------------------- #
def _say_tts(script: str, out_path: Path | str, cfg: Config) -> Path:
    """Local fallback narrator (macOS Samantha) — no API quota involved."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    aiff = out.with_suffix(".aiff")
    reels_cfg = getattr(cfg, "reels", None)
    voice = str(getattr(reels_cfg, "local_voice", "Samantha") or "Samantha")
    rate = max(150, min(260, int(getattr(reels_cfg, "local_rate", 205) or 205)))
    subprocess.run(["say", "-v", voice, "-r", str(rate), "-o", str(aiff), script],
                   check=True, timeout=180)
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(aiff), "-ar", "24000", "-ac", "1", str(out)],
        check=True, capture_output=True, timeout=180,
    )
    aiff.unlink(missing_ok=True)
    return out


def make_chime_track(
    out_path: Path | str,
    answer_starts: list[float],
    total: float,
    strength: float = 0.16,
) -> Path:
    """Write a subtle two-tone chime bed with one ding per answer reveal.

    Generated locally with the stdlib so no audio assets or API calls are
    needed. It is mixed under the narration at a low level by ffmpeg.
    """
    import math
    import struct
    import wave

    rate = 24000
    sample_count = int(max(0.1, total) * rate)
    samples = bytearray(sample_count * 2)  # 16-bit mono, silence by default
    ding_samples = int(0.42 * rate)

    for start in answer_starts:
        begin = int(max(0.0, start) * rate)
        for i in range(ding_samples):
            pos = begin + i
            if pos >= sample_count:
                break
            t = i / rate
            envelope = math.exp(-7.5 * t)
            tone = (
                math.sin(2 * math.pi * 880 * t)
                + 0.45 * math.sin(2 * math.pi * 1320 * t)
            ) * envelope * strength
            value = int(max(-1.0, min(1.0, tone)) * 32767)
            samples[2 * pos:2 * pos + 2] = struct.pack("<h", value)

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(samples))
    return out


def make_silence(out_path: Path | str, seconds: float) -> Path:
    """Write a short silent WAV (used for the closing card, no TTS call)."""
    import wave

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x00\x00" * int(24000 * max(0.05, seconds)))
    return out


def tts_prompt(script: str, cfg: Config) -> str:
    """Build the Gemini TTS direction from the configured voice and pace."""
    reels = getattr(cfg, "reels", None)
    voice = str(getattr(reels, "voice", "") or "English female, calm and friendly")
    pace = str(getattr(reels, "pace", "") or "slightly slow, professional")
    return (
        f"Use this voice: {voice}. Read the following quiz aloud at a {pace} pace. "
        "Use clear pronunciation, deliberate pacing and a brief pause between "
        "sentences. Sound like a polished English lesson presenter, not a robot. "
        "Do not translate it, do not add any extra words, and do not read any "
        f"stage directions.\n\n{script}"
    )


def synthesize_voice(script: str, out_path: Path | str, cfg: Config) -> Path:
    """Render ``script`` to a WAV file (Gemini TTS, local fallback on quota)."""
    global _tts_fallback
    reels = getattr(cfg, "reels", None)
    provider = _tts_fallback or str(getattr(reels, "tts_provider", "gemini") or "gemini")
    if provider == "say":
        return _say_tts(script, out_path, cfg)
    if not cfg.llm.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is required for reel voiceover")

    from google import genai

    # Without a timeout a stalled TTS request can hang the scheduler for hours.
    client = genai.Client(
        api_key=cfg.llm.gemini_api_key,
        http_options=genai.types.HttpOptions(timeout=180_000),
    )
    reels = getattr(cfg, "reels", None)
    model = getattr(reels, "tts_model", "gemini-3.8-flash-tts") or "gemini-3.8-flash-tts"
    prompt = tts_prompt(script, cfg)

    transient = ("429", "503", "unavailable", "high demand", "overloaded", "resource_exhausted")
    last: Exception | None = None
    for attempt, delay in enumerate([0, 2, 5, 10, 20]):
        if delay:
            time.sleep(delay)
        try:
            response = client.models.generate_content(model=model, contents=prompt)
            for part in response.candidates[0].content.parts:
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    out = Path(out_path)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(inline.data)
                    log.info("Voiceover ready: %s bytes via %s", len(inline.data), model)
                    return out
            raise RuntimeError("TTS response did not contain audio")
        except Exception as e:  # noqa: BLE001 - SDK raises varied types
            last = e
            message = str(e).lower()
            if "resource_exhausted" in message or "quota" in message:
                log.warning("Gemini TTS quota exhausted; switching to local voice")
                _tts_fallback = "say"
                return _say_tts(script, out_path, cfg)
            if not any(token in message for token in transient):
                raise
            log.warning("TTS retry %s/5: %s", attempt + 1, str(e)[:120])
    raise RuntimeError(f"TTS failed after retries: {last}")


# --------------------------------------------------------------------------- #
# Image + audio -> Reel video
# --------------------------------------------------------------------------- #
def probe_duration(path: Path | str) -> float:
    """Return media duration in seconds.

    WAV is read with the stdlib ``wave`` module (ffprobe is not installed on
    every machine); other formats fall back to ffprobe / ffmpeg's own output.
    """
    path = Path(path)
    if path.suffix.lower() == ".wav":
        try:
            import wave

            with wave.open(str(path), "rb") as wav:
                rate = wav.getframerate()
                if rate:
                    return wav.getnframes() / float(rate)
        except (OSError, EOFError, wave.Error):  # pragma: no cover - defensive
            pass

    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=nw=1:nk=1", str(path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip():
            return float(result.stdout.strip())
    except (FileNotFoundError, OSError, ValueError):
        pass

    # Last resort: ffmpeg prints "Duration: HH:MM:SS.ms" on stderr.
    result = subprocess.run(
        ["ffmpeg", "-i", str(path)], capture_output=True, text=True, timeout=30
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if match:
        h, m, s = match.groups()
        return int(h) * 3600 + int(m) * 60 + float(s)
    raise RuntimeError(f"Could not determine duration of {path}")


def ffmpeg_command(
    image: Path | str,
    voice: Path | str,
    out: Path | str,
    cfg: Config,
    duration: float,
    background: Path | str | None = None,
) -> list[str]:
    """Build the deterministic ffmpeg command used to render a reel."""
    reels = getattr(cfg, "reels", None)
    fps = max(24, min(60, int(getattr(reels, "fps", 30) or 30)))
    frames = max(1, int(duration * fps))
    W, H = getattr(cfg, "image_size", (1080, 1920))
    if W / H > 9 / 16:
        W = int(H * 9 / 16)
    else:
        H = int(W * 16 / 9)
    W, H = (W // 2) * 2, (H // 2) * 2

    zoom_w, zoom_h = W * 3, H * 3  # headroom for the slow zoom
    video_filter = (
        f"[0:v]scale={zoom_w}:{zoom_h}:force_original_aspect_ratio=increase,"
        f"crop={zoom_w}:{zoom_h},"
        f"zoompan=z='min(1+0.10*on/{frames},1.10)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:"
        f"s={W}x{H}:fps={fps},setsar=1,format=yuv420p[v]"
    )

    fade_out_start = max(0.0, duration - 0.8)
    voice_filter = (
        "[1:a]aresample=48000,"
        "aformat=sample_fmts=fltp:channel_layouts=stereo,"
        "afade=t=in:st=0:d=0.3,"
        f"afade=t=out:st={fade_out_start:.3f}:d=0.8[voice]"
    )
    if background:
        volume = float(getattr(reels, "background_volume", 0.12) or 0.0)
        volume = max(0.0, min(1.0, volume))
        bg_fade_start = max(0.0, duration - 1.0)
        audio_filter = (
            voice_filter + ";" +
            f"[2:a]volume={volume:.3f},aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            "afade=t=in:st=0:d=1.0,"
            f"afade=t=out:st={bg_fade_start:.3f}:d=1.0[bg];"
            "[voice][bg]amix=inputs=2:duration=first:dropout_transition=2,"
            "alimiter=limit=0.95[a]"
        )
    else:
        audio_filter = voice_filter + ";[voice]alimiter=limit=0.95[a]"

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps), "-i", str(image),
        "-i", str(voice),
    ]
    if background:
        cmd += ["-stream_loop", "-1", "-i", str(background)]
    cmd += [
        "-filter_complex", video_filter + ";" + audio_filter,
        "-map", "[v]", "-map", "[a]",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(out),
    ]
    return cmd


def reveal_ffmpeg_command(
    frames: list[Path],
    voices: list[Path],
    voice_durations: list[float],
    segment_durations: list[float],
    cfg: Config,
    out: Path | str,
    kinds: list[str] | None = None,
    chime: Path | str | None = None,
) -> list[str]:
    """One ffmpeg command that concatenates all question/answer/closing clips.

    ``kinds`` marks each clip as ``question``, ``answer`` or ``closing`` so the
    ``reels.animation`` settings can give questions a fade-up and answers a
    subtle pop while keeping the default crossfade transition. ``chime`` is an
    optional low-volume audio bed with a ding at each answer reveal.
    """
    reels = getattr(cfg, "reels", None)
    fps = max(24, min(60, int(getattr(reels, "fps", 30) or 30)))
    fade = max(0.0, min(1.0, float(getattr(reels, "fade_seconds", 0.35) or 0.0)))
    production = _style_block(cfg, "production")
    enhance = bool(production.get("voice_enhance", True))
    ken_burns = str(production.get("ken_burns", "alternating") or "alternating").lower()
    anim = _style_block(cfg, "animation")
    transition = str(anim.get("transition", "crossfade") or "crossfade").lower()
    use_fade = transition not in {"none", "cut", "off", "hard_cut"}
    question_anim = str(anim.get("question", "fade_up") or "").lower()
    options_anim = str(anim.get("options", "pop") or "").lower()
    kinds = list(kinds or ["frame"] * len(frames))
    W, H = getattr(cfg, "image_size", (1080, 1920))
    if W / H > 9 / 16:
        W = int(H * 9 / 16)
    else:
        H = int(W * 16 / 9)
    W, H = (W // 2) * 2, (H // 2) * 2

    cmd: list[str] = ["ffmpeg", "-y"]
    for frame, duration in zip(frames, segment_durations):
        cmd += [
            "-loop", "1", "-framerate", str(fps),
            "-t", f"{duration:.3f}", "-i", str(frame),
        ]
    for voice in voices:
        cmd += ["-i", str(voice)]
    if chime:
        cmd += ["-i", str(chime)]

    audio_offset = len(frames)
    filters: list[str] = []
    concat = ""
    for index, duration in enumerate(segment_durations):
        frames_count = max(1, int(duration * fps))
        kind = kinds[index] if index < len(kinds) else "frame"
        zoom = "min(1+0.045*on/{n},1.05)"
        x_pos = "iw/2-(iw/zoom/2)"
        y_pos = "ih/2-(ih/zoom/2)"
        if kind == "answer" and options_anim == "pop":
            zoom = "min(1+0.075*on/{n},1.08)"
        if ken_burns == "alternating":
            drift = (0.35, 0.65, 0.50, 0.70)[index % 4]
            x_pos = (
                f"iw/2-(iw/zoom/2)+({drift - 0.5:.3f})*iw*0.05*(1-min(on/{{n}},1))"
            )
        if kind == "question" and question_anim == "fade_up":
            y_pos = f"ih/2-(ih/zoom/2)+{max(4, int(H * 0.05))}*(1-min(on/{{n}},1))"
        zoom = zoom.format(n=frames_count)
        x_pos = x_pos.format(n=frames_count)
        y_pos = y_pos.format(n=frames_count)
        fades = ""
        if use_fade and fade > 0:
            fade_out = max(0.0, duration - fade)
            fades = (
                f"fade=t=in:st=0:d={fade:.3f},"
                f"fade=t=out:st={fade_out:.3f}:d={fade:.3f},"
            )
        filters.append(
            f"[{index}:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},"
            f"zoompan=z='{zoom}':"
            f"x='{x_pos}':y='{y_pos}':d=1:"
            f"s={W}x{H}:fps={fps},"
            f"{fades}"
            f"trim=duration={duration:.3f},setpts=PTS-STARTPTS,format=yuv420p[v{index}]"
        )
        padding = max(0.0, duration - voice_durations[index])
        filters.append(
            f"[{audio_offset + index}:a]aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"apad=pad_dur={padding:.3f},atrim=duration={duration:.3f},"
            f"asetpts=PTS-STARTPTS[a{index}]"
        )
        concat += f"[v{index}][a{index}]"
    filters.append(f"{concat}concat=n={len(frames)}:v=1:a=1[v][amixed]")

    total = sum(segment_durations)
    mixed = "[amixed]"
    if chime:
        chime_input = len(frames) + len(voices)
        filters.append(
            f"[{chime_input}:a]aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atrim=duration={total:.3f},asetpts=PTS-STARTPTS[chimebed]"
        )
        filters.append(
            "[amixed][chimebed]amix=inputs=2:duration=first:dropout_transition=0[mixed]"
        )
        mixed = "[mixed]"

    # Broadcast-style loudness control: trim rumble, gently compress the
    # narration, then keep the peak below clipping.
    polish = (
        "highpass=f=80,acompressor=threshold=-20dB:ratio=3:attack=10:release=140,"
        "alimiter=limit=0.95"
    ) if enhance else "alimiter=limit=0.95"
    filters.append(f"{mixed}{polish}[a]")
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[v]", "-map", "[a]",
        "-t", f"{total:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(out),
    ]
    return cmd


def _fit_timing(
    questions: list[ReelQuestion],
    voice_durations: list[float],
    pause: float,
    hold: float,
    closing_hold: float,
    max_duration: float,
) -> tuple[float, float, float, float]:
    """Shorten pauses/holds (never questions) until the reel fits the limit."""
    n = len(questions)
    voice_total = sum(voice_durations)
    total = voice_total + n * (pause + hold) + closing_hold
    while total > max_duration and (pause > 2.0 or hold > 1.0 or closing_hold > 1.5):
        if pause > 2.0:
            pause = max(2.0, pause - 0.5)
        elif hold > 1.0:
            hold = max(1.0, hold - 0.25)
        else:
            closing_hold = max(1.5, closing_hold - 0.5)
        total = voice_total + n * (pause + hold) + closing_hold
    return pause, hold, closing_hold, total


def build_reveal_reel(
    image: Path | str,
    record: dict,
    cfg: Config,
    out_path: Path | str,
    audio_override: Path | str | None = None,
) -> Path:
    """Render a reel with one question, reveal, then next question."""
    from .overlay import quiz_reel_frame

    global _tts_fallback
    _tts_fallback = None  # each reel gets a fresh chance at Gemini TTS
    questions = parse_reel_questions(record, cfg)
    reels = getattr(cfg, "reels", None)
    max_duration = float(getattr(reels, "max_duration", 90) or 90)
    pause = float(getattr(reels, "thinking_pause", 4.0))
    hold = float(getattr(reels, "answer_hold", 2.5))
    closing_hold = float(getattr(reels, "closing_hold", 3.0))
    cap = max(6, int(getattr(reels, "explanation_max_words", 18) or 18))
    production = _style_block(cfg, "production")
    want_intro = bool(production.get("intro_card", True))
    want_score = bool(production.get("score_card", True))

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = out_path.parent / f".reel-{out_path.stem}"
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    try:
        for attempt in range(6):
            frames: list[Path] = []
            voices: list[Path] = []
            kinds: list[str] = []
            trimmed = [
                replace(q, explanation=trim_explanation(q.explanation, cap)) for q in questions
            ]
            cta = closing_script(record, cfg)

            if want_intro:
                frames.append(quiz_reel_frame(
                    work / "intro.jpg", cfg, intro=True,
                    position=1, total=len(trimmed),
                ))
                voices.append(make_silence(work / "intro.wav", 0.1))
                kinds.append("intro")

            for index, q in enumerate(trimmed, start=1):
                q_frame = quiz_reel_frame(
                    work / f"q{index}.jpg", cfg, question=q.__dict__,
                    reveal=False, position=index, total=len(trimmed),
                )
                a_frame = quiz_reel_frame(
                    work / f"a{index}.jpg", cfg, question=q.__dict__,
                    reveal=True, position=index, total=len(trimmed),
                )
                q_wav = work / f"q{index}.wav"
                a_wav = work / f"a{index}.wav"
                synthesize_voice(question_script(q), q_wav, cfg)
                synthesize_voice(answer_script(q), a_wav, cfg)
                frames += [q_frame, a_frame]
                voices += [q_wav, a_wav]
                kinds += ["question", "answer"]

            if want_score:
                frames.append(quiz_reel_frame(
                    work / "score.jpg", cfg, score=True, cta=cta,
                    position=len(trimmed), total=len(trimmed),
                ))
                voices.append(make_silence(work / "score.wav", 0.1))
                kinds.append("score")

            closing_frame = quiz_reel_frame(
                work / "closing.jpg", cfg, closing=True, cta=cta,
                position=len(trimmed), total=len(trimmed),
            )
            # Closing card is text-only: this keeps a 5-question reel at exactly
            # 10 Gemini TTS calls/day (2 per question), within the free-tier cap.
            closing_wav = make_silence(work / "closing.wav", 0.1)
            frames.append(closing_frame)
            voices.append(closing_wav)
            kinds.append("closing")

            voice_durations = [probe_duration(p) for p in voices]
            card_time = sum(1.6 for k in kinds if k in {"intro", "score"})
            pause, hold, closing_hold, total = _fit_timing(
                trimmed, voice_durations, pause, hold, closing_hold,
                max_duration - card_time,
            )
            # ``total`` excludes the silent intro/score card holds, which were
            # already subtracted from the budget passed to _fit_timing.
            real_total = total + card_time
            if real_total <= max_duration:
                break
            if cap <= 6:
                raise ReelError(
                    f"Reel would be {real_total:.1f}s even with 6-word explanations; "
                    f"limit is {max_duration:.0f}s. Shorten the questions instead."
                )
            cap = max(6, cap - 5)
            log.warning(
                "Reel too long (%.1fs); shortening explanations to %s words",
                real_total, cap,
            )
        else:  # pragma: no cover - loop always breaks or raises
            raise ReelError("Could not fit the reel into the duration limit")

        segment_durations: list[float] = []
        for index, voice_duration in enumerate(voice_durations):
            kind = kinds[index]
            if kind == "closing":
                extra = closing_hold
            elif kind == "answer":
                extra = hold
            elif kind in {"intro", "score"}:
                extra = 1.5  # silent branded card hold
            else:
                extra = pause
            segment_durations.append(voice_duration + extra)

        chime_path: Path | None = None
        if production.get("reveal_chime", True) and not audio_override:
            answer_starts: list[float] = []
            cursor = 0.0
            for index, segment in enumerate(segment_durations):
                if kinds[index] == "answer":
                    answer_starts.append(cursor)
                cursor += segment
            chime_path = make_chime_track(work / "chime.wav", answer_starts, cursor)
        cmd = reveal_ffmpeg_command(
            frames, voices, voice_durations, segment_durations, cfg, out_path,
            kinds=kinds, chime=chime_path,
        )
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()[-1200:]}")
        log.info(
            "Reveal reel rendered: %s (%.1fs, %s questions)",
            out_path, sum(segment_durations), len(questions),
        )
        return out_path
    finally:
        shutil.rmtree(work, ignore_errors=True)


def build_reel(
    image: Path | str,
    record: dict,
    cfg: Config,
    out_path: Path | str,
    audio_override: Path | str | None = None,
) -> Path:
    """Generate the finished MP4. Returns ``out_path``."""
    image = Path(image)
    if not image.is_file():
        raise FileNotFoundError(f"Reel image not found: {image}")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    reels = getattr(cfg, "reels", None)
    visual = str(_style_block(cfg, "production").get("visual", "cinematic") or "cinematic").lower()
    if visual in {"worksheet", "worksheet_scroll"}:
        # Reference "Overnight Quiz" style: one long scrolling worksheet,
        # music only, no answer reveal in the video.
        from .worksheet_reel import build_worksheet_reel

        return build_worksheet_reel(record, cfg, out_path, audio_override)
    if bool(getattr(reels, "reveal_mode", True)):
        return build_reveal_reel(image, record, cfg, out_path, audio_override)

    background = audio_override or (getattr(reels, "audio_path", "") or "")
    if background and not Path(background).is_file():
        log.warning("Islamic audio not found, rendering voice-only reel: %s", background)
        background = ""

    script = voice_script(record, cfg)
    log.info("Reel narration (%s chars): %s", len(script), script[:120])

    # Temp WAV next to the output so ffmpeg can read it; removed after render.
    voice_tmp = out_path.parent / f".voice-{out_path.stem}.wav"
    try:
        synthesize_voice(script, voice_tmp, cfg)
        duration = probe_duration(voice_tmp)
        max_duration = int(getattr(reels, "max_duration", 90) or 90)
        if duration > max_duration:
            log.warning("Voice is %.1fs, capping reel at %ss", duration, max_duration)
            duration = float(max_duration)
        if duration < 3:
            duration = 3.0

        cmd = ffmpeg_command(image, voice_tmp, out_path, cfg, duration, background or None)
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()[-1000:]}")
        log.info("Reel rendered: %s (%.1fs)", out_path, duration)
        return out_path
    finally:
        try:
            voice_tmp.unlink(missing_ok=True)
        except OSError:
            pass
