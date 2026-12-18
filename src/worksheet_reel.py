"""Scrolling quiz-worksheet reel (the "Overnight Quiz" reference style).

Instead of the cinematic one-question-at-a-time look, the whole quiz is drawn
as one long worksheet: a bold title, numbered questions with bulleted options
and a "Comment your score!" footer. The text is written on typewriter-style,
then the camera holds on each question and smoothly scrolls down the list
over an abstract animated background (gray ribs + drifting teal strands).
No answers are revealed in the video; a royalty-free music loop generated
with the stdlib plays underneath (no voiceover, matching the reference).

All layout/timing/audio helpers are pure (Pillow + stdlib only) so they can be
unit-tested offline. ``build_worksheet_reel`` pipes raw frames into ffmpeg.
"""
from __future__ import annotations

import math
import random
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import Config
from .logger import get_logger
from .overlay import FONT_DIR
from .reel_visual import _canvas_size
from .reels import (
    ReelQuestion,
    parse_reel_questions,
    probe_duration,
    question_script,
    synthesize_voice,
)

log = get_logger("worksheet_reel")

INK = (18, 18, 20, 255)

# The reference face is a bold grotesque (Arial/Helvetica family) stretched
# vertically ~1.4x; prefer Arial Bold, fall back to the bundled brand font.
_FONT_CANDIDATES = [
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 1),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    (str(FONT_DIR / "AvenirNext.ttc"), 0),
]


def _load_bold(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path, index in _FONT_CANDIDATES:
        if not Path(path).exists():
            continue
        for try_idx in (index, 0):
            try:
                return ImageFont.truetype(path, size, index=try_idx)
            except Exception:  # noqa: BLE001 - try the next face/file
                continue
    return ImageFont.load_default()


def _style_block(cfg: Config) -> dict:
    reels = getattr(cfg, "reels", None)
    style = dict(getattr(reels, "style", {}) or {}) if reels is not None else {}
    block = style.get("worksheet")
    return dict(block) if isinstance(block, dict) else {}


# --------------------------------------------------------------------------- #
# Worksheet layout (pure Pillow)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class SheetLine:
    """One rendered line of text placed on the tall worksheet."""

    image: Image.Image  # RGBA strip, transparent background
    x: int
    y: int


@dataclass
class Worksheet:
    sheet: Image.Image          # tall RGBA image with every line baked in
    lines: list[SheetLine]      # same lines, kept for the write-on intro
    question_y: list[int]       # top y of each question block
    height: int
    max_scroll: int


def _line_strip(text: str, font, stretch: float) -> Image.Image:
    """Render one line of near-black bold text, stretched vertically."""
    bbox = font.getbbox(text)
    w = max(1, bbox[2] - bbox[0])
    h = max(1, bbox[3] - bbox[1])
    pad = 4
    img = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=INK)
    if stretch != 1.0:
        img = img.resize(
            (img.width, max(1, int(img.height * stretch))), Image.LANCZOS
        )
    return img


def _wrap(text: str, font, max_width: int) -> list[str]:
    words = str(text).split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if font.getlength(trial) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def build_worksheet(
    questions: list[ReelQuestion], title: str, cfg: Config
) -> Worksheet:
    """Draw the full quiz as one tall scrolling worksheet."""
    w, h = _canvas_size(cfg)
    s = w / 1080.0
    ws = _style_block(cfg)
    stretch = max(1.0, min(2.0, float(ws.get("text_stretch", 1.42) or 1.42)))

    margin = int(100 * s)
    # Keep a clear right-hand column so the brand badge never covers text.
    max_w = w - margin - int(220 * s)
    q_size = int(54 * s)
    o_size = int(40 * s)
    q_font = _load_bold(q_size)
    o_font = _load_bold(o_size)
    bullet = "•  "
    bullet_w = int(o_font.getlength(bullet))

    lines: list[SheetLine] = []
    question_y: list[int] = []
    y = int(560 * s)  # empty textured headroom above the title, like the reference

    # Title: one line, shrunk until it fits.
    t_size = int(78 * s)
    while t_size > int(44 * s):
        t_font = _load_bold(t_size)
        if t_font.getlength(title) <= max_w:
            break
        t_size -= 2
    strip = _line_strip(title, t_font, stretch)
    lines.append(SheetLine(strip, (w - strip.width) // 2, y))
    y += strip.height + int(84 * s)

    for q in questions:
        question_y.append(y)
        q_text = f"{q.number}) {q.question}"
        wrapped = _wrap(q_text, q_font, max_w)
        for piece in wrapped:
            strip = _line_strip(piece, q_font, stretch)
            lines.append(SheetLine(strip, margin, y))
            y += strip.height + int(10 * s)
        y += int(46 * s)  # question -> first option

        for _label, option in q.options:
            opt_lines = _wrap(option, o_font, max_w - bullet_w)
            for idx, piece in enumerate(opt_lines):
                text = bullet + piece if idx == 0 else piece
                x = margin + (0 if idx == 0 else bullet_w)
                strip = _line_strip(text, o_font, stretch)
                lines.append(SheetLine(strip, x, y))
                y += strip.height + int(30 * s)
        y += int(56 * s)  # gap before the next question

    y += int(94 * s)
    footer = _line_strip("Comment your score!", _load_bold(int(54 * s)), stretch)
    lines.append(SheetLine(footer, (w - footer.width) // 2, y))
    y += footer.height + int(900 * s)  # tail room so the last stop shows the footer

    sheet = Image.new("RGBA", (w, y), (0, 0, 0, 0))
    for line in lines:
        sheet.paste(line.image, (line.x, line.y), line.image)
    return Worksheet(
        sheet=sheet, lines=lines, question_y=question_y,
        height=y, max_scroll=max(0, y - h),
    )


# --------------------------------------------------------------------------- #
# Camera / timing plan (pure)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ScrollSegment:
    kind: str  # write_on | hold | scroll
    start: float
    duration: float
    y0: float
    y1: float


def scroll_plan(
    waypoints: list[float],
    write_on: float = 1.8,
    first_hold: float = 5.0,
    hold: float = 6.5,
    scroll: float = 2.2,
    end_hold: float = 4.5,
    max_duration: float | None = None,
) -> list[ScrollSegment]:
    """Hold -> smooth scroll -> hold segments visiting every waypoint."""
    points: list[float] = []
    for p in waypoints:
        if not points or abs(p - points[-1]) >= 1.0:
            points.append(float(p))
    if not points:
        points = [0.0]
    # A tiny final pan (footer already on screen) merges into the last hold.
    if len(points) > 2 and points[-1] - points[-2] < 140:
        points.pop()

    def build(wo, fh, hd, sc, eh):
        segs: list[ScrollSegment] = []
        t = 0.0
        segs.append(ScrollSegment("write_on", t, wo, 0.0, 0.0)); t += wo
        if len(points) == 1:
            segs.append(ScrollSegment("hold", t, fh + eh, points[0], points[0]))
            return segs
        segs.append(ScrollSegment("hold", t, fh, points[0], points[0])); t += fh
        for i in range(1, len(points)):
            segs.append(ScrollSegment("scroll", t, sc, points[i - 1], points[i])); t += sc
            dwell = eh if i == len(points) - 1 else hd
            segs.append(ScrollSegment("hold", t, dwell, points[i], points[i])); t += dwell
        return segs

    segs = build(write_on, first_hold, hold, scroll, end_hold)
    if max_duration:
        total = sum(seg.duration for seg in segs)
        while total > max_duration and (hold > 2.5 or first_hold > 2.5 or end_hold > 2.0):
            if hold > 2.5:
                hold = max(2.5, hold - 0.5)
            elif first_hold > 2.5:
                first_hold = max(2.5, first_hold - 0.5)
            else:
                end_hold = max(2.0, end_hold - 0.5)
            segs = build(write_on, first_hold, hold, scroll, end_hold)
            total = sum(seg.duration for seg in segs)
    return segs


def plan_duration(plan: list[ScrollSegment]) -> float:
    return sum(seg.duration for seg in plan)


def camera_y(plan: list[ScrollSegment], t: float) -> float:
    """Camera position at time ``t`` (smoothstep easing on scroll segments)."""
    for seg in plan:
        if t < seg.start + seg.duration:
            if seg.kind != "scroll" or seg.duration <= 0:
                return seg.y0
            p = max(0.0, min(1.0, (t - seg.start) / seg.duration))
            eased = p * p * (3 - 2 * p)
            return seg.y0 + (seg.y1 - seg.y0) * eased
    return plan[-1].y1 if plan else 0.0


def worksheet_waypoints(ws: Worksheet, cfg: Config) -> list[float]:
    """Camera stops: title screen, then each question near the top third."""
    _w, h = _canvas_size(cfg)
    offset = int(h * 0.22)
    points = [0.0]
    for qy in ws.question_y[1:]:
        points.append(float(max(0, min(ws.max_scroll, qy - offset))))
    points.append(float(ws.max_scroll))
    return points


def voiced_plan(
    question_stops: list[float],
    final_y: float,
    intro_dur: float,
    question_durs: list[float],
    closing_dur: float,
    thinking_pause: float = 2.5,
    scroll: float = 2.2,
    write_on_min: float = 1.8,
    max_duration: float | None = None,
) -> tuple[list[ScrollSegment], list[tuple[float, int]]]:
    """Camera plan driven by narration lengths.

    Returns ``(segments, voice_events)``; each voice event is
    ``(start_seconds, input_index)`` with 0 = intro, 1..n = questions,
    n+1 = closing. The camera holds on each question while it is read,
    then pans to the next one.
    """
    n = len(question_durs)
    points = [float(p) for p in question_stops[:n]]
    while len(points) < n:
        points.append(points[-1] if points else 0.0)
    need_pan = bool(points) and final_y - points[-1] >= 140

    def build(pause: float):
        segs: list[ScrollSegment] = []
        voices: list[tuple[float, int]] = []
        t = 0.0
        wo = max(write_on_min, intro_dur + 0.3)
        segs.append(ScrollSegment("write_on", t, wo, 0.0, 0.0))
        voices.append((0.15, 0))
        t += wo
        for i in range(n):
            if i > 0:
                segs.append(ScrollSegment("scroll", t, scroll, points[i - 1], points[i]))
                t += scroll
            dur = question_durs[i] + pause
            segs.append(ScrollSegment("hold", t, dur, points[i], points[i]))
            voices.append((t + 0.1, i + 1))
            t += dur
        end_y = points[-1] if points else 0.0
        if need_pan:
            segs.append(ScrollSegment("scroll", t, scroll, points[-1], final_y))
            t += scroll
            end_y = final_y
        cd = closing_dur + 1.2
        segs.append(ScrollSegment("hold", t, cd, end_y, end_y))
        voices.append((t + 0.2, n + 1))
        t += cd
        return segs, voices

    segs, voices = build(thinking_pause)
    if max_duration:
        total = sum(seg.duration for seg in segs)
        while total > max_duration and thinking_pause > 1.2:
            thinking_pause = max(1.2, thinking_pause - 0.4)
            segs, voices = build(thinking_pause)
            total = sum(seg.duration for seg in segs)
    return segs, voices


# --------------------------------------------------------------------------- #
# Animated background (abstract ribbed texture + drifting colour strands)
# --------------------------------------------------------------------------- #
class WorksheetBackground:
    """Procedural stand-in for the reference's abstract texture footage."""

    def __init__(self, w: int, h: int, seed: int = 11):
        self.w, self.h = w, h
        rnd = random.Random(seed)
        period = max(4, w // 4)  # exact divisor so the row can wrap seamlessly
        row = bytearray(w)
        for x in range(w):
            row[x] = int(172 + 66 * (0.5 + 0.5 * math.cos(2 * math.pi * x / period)))
        self.rib_row = bytes(row)

        self.grain: list[Image.Image] = []
        for _ in range(3):
            g = Image.frombytes("L", (w // 2, h // 2), rnd.randbytes((w // 2) * (h // 2)))
            g = g.resize((w, h), Image.NEAREST)
            alpha = g.point(lambda v: 6 + v // 40)
            g = g.convert("RGBA")
            g.putalpha(alpha)
            self.grain.append(g)

        gh = int(h * 0.30)
        col = Image.new("RGBA", (1, gh))
        for yy in range(gh):
            alpha = int(225 * (1 - yy / gh) ** 1.4)
            col.putpixel((0, yy), (88, 148, 152, alpha))
        self.top = col.resize((w, gh), Image.NEAREST)

        mask = Image.new("L", (64, 64))
        for yy in range(64):
            for xx in range(64):
                d = math.hypot(xx - 31.5, yy - 31.5) / 32.0
                mask.putpixel((xx, yy), int(255 * max(0.0, 1 - d) ** 1.7))
        colors = [
            (64, 150, 150, 82), (96, 168, 110, 66), (196, 92, 72, 58),
            (226, 186, 138, 62), (70, 120, 160, 58),
        ]
        self.strands: list[tuple[Image.Image, float, float, float, float, float]] = []
        sw, sh = int(w * 0.75), int(h * 0.5)
        for i, (r, g, b, a) in enumerate(colors):
            sprite = Image.new("RGBA", (sw, sh), (r, g, b, 0))
            sprite.putalpha(mask.resize((sw, sh)).point(lambda v: v * a // 255))
            base_x = w * (0.02 + 0.17 * i)
            base_y = (i / len(colors)) * (h + sh)
            self.strands.append((
                sprite, base_x, base_y,
                0.10 + 0.04 * i, 1.7 * i, 24.0 + 6.0 * i,
            ))
        self._sh = sh

    def frame(self, t: float) -> Image.Image:
        shift = int(t * 22) % len(self.rib_row)
        row = self.rib_row[shift:] + self.rib_row[:shift]
        base = Image.frombytes("L", (self.w, 1), row)
        base = base.resize((self.w, self.h), Image.NEAREST).convert("RGB")
        for sprite, bx, by, speed, phase, drift in self.strands:
            x = int(bx + self.w * 0.16 * math.sin(t * speed + phase))
            y = int((by - t * drift) % (self.h + self._sh)) - self._sh // 2
            base.paste(sprite, (x, y), sprite)
        base.paste(self.top, (0, 0), self.top)
        grain = self.grain[int(t * 9) % len(self.grain)]
        base.paste(grain, (0, 0), grain)
        return base


# --------------------------------------------------------------------------- #
# Simple clean background (maximum text clarity)
# --------------------------------------------------------------------------- #
class SimpleBackground:
    """Static light gradient — no texture, no motion, text stays crisp."""

    def __init__(self, w: int, h: int):
        top, bottom = (250, 251, 252), (231, 238, 242)
        col = Image.new("RGB", (1, h))
        for y in range(h):
            p = y / max(1, h - 1)
            col.putpixel((0, y), tuple(
                int(top[k] + (bottom[k] - top[k]) * p) for k in range(3)
            ))
        frame = col.resize((w, h), Image.NEAREST)
        gh = max(1, int(h * 0.12))  # faint teal wash up top for brand warmth
        tcol = Image.new("RGBA", (1, gh))
        for y in range(gh):
            tcol.putpixel((0, y), (122, 176, 180, int(46 * (1 - y / gh))))
        wash = tcol.resize((w, gh), Image.NEAREST)
        frame.paste(wash, (0, 0), wash)
        self._frame = frame

    def frame(self, t: float) -> Image.Image:
        return self._frame.copy()


# --------------------------------------------------------------------------- #
# Royalty-free music loop (stdlib synth, no assets, no API)
# --------------------------------------------------------------------------- #
def make_music_track(out_path: Path | str, seconds: float, bpm: int = 104) -> Path:
    """Soft upbeat loop: warm pad + plucked arpeggio + gentle kick/hats."""
    import array
    import wave

    rate = 44100
    n = max(1, int(seconds * rate))
    buf = array.array("d", [0.0]) * n
    bar = 4 * 60.0 / bpm
    # Cmaj7 -> Am7 -> Fmaj7 -> G (low register for the pad)
    chords = [
        [130.81, 164.81, 196.00, 246.94],
        [110.00, 130.81, 164.81, 196.00],
        [87.31, 110.00, 130.81, 164.81],
        [98.00, 123.47, 146.83, 196.00],
    ]
    rnd = random.Random(7)
    two_pi = 2 * math.pi

    # Pad: one sustained chord per bar with a slow attack/release.
    bar_count = int(n / (bar * rate)) + 1
    for b in range(bar_count):
        start = int(b * bar * rate)
        length = int(bar * rate)
        chord = chords[b % 4]
        for i in range(length):
            pos = start + i
            if pos >= n:
                break
            tt = i / rate
            env = min(1.0, tt / 0.4) * min(1.0, (bar - tt) / 0.5 + 1.0)
            env = max(0.0, min(1.0, env))
            v = 0.0
            for f in chord:
                v += math.sin(two_pi * f * tt) + 0.35 * math.sin(two_pi * f * 2.003 * tt)
            buf[pos] += v * 0.045 * env

    # Plucked arpeggio in eighth notes.
    step = bar / 8
    note_count = int(n / (step * rate)) + 1
    for k in range(note_count):
        start = int(k * step * rate)
        chord = chords[int(k // 8) % 4]
        f = chord[k % 4] * 2
        length = int(0.55 * rate)
        for i in range(length):
            pos = start + i
            if pos >= n:
                break
            tt = i / rate
            env = math.exp(-6.0 * tt)
            v = (math.sin(two_pi * f * tt)
                 + 0.30 * math.sin(two_pi * f * 2 * tt)
                 + 0.12 * math.sin(two_pi * f * 3 * tt))
            buf[pos] += v * 0.16 * env

    # Gentle kick on beats 1 & 3, tiny noise hats on the off-beats.
    beat = bar / 4
    beat_count = int(n / (beat * rate)) + 1
    for b in range(beat_count):
        start = int(b * beat * rate)
        if b % 2 == 0:
            length = int(0.13 * rate)
            for i in range(length):
                pos = start + i
                if pos >= n:
                    break
                tt = i / rate
                f = 110 * math.exp(-18 * tt) + 42
                buf[pos] += math.sin(two_pi * f * tt) * 0.24 * math.exp(-22 * tt)
        else:
            length = int(0.035 * rate)
            for i in range(length):
                pos = start + i
                if pos >= n:
                    break
                buf[pos] += (rnd.random() * 2 - 1) * 0.045 * math.exp(-60 * i / rate)

    fade_in, fade_out = int(0.8 * rate), int(1.5 * rate)
    frames = bytearray(n * 2)
    import struct
    for i in range(n):
        v = math.tanh(buf[i] * 1.25) * 0.9
        if i < fade_in:
            v *= i / fade_in
        if i >= n - fade_out:
            v *= max(0.0, (n - i) / fade_out)
        frames[2 * i:2 * i + 2] = struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767))

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return out


# --------------------------------------------------------------------------- #
# ffmpeg assembly
# --------------------------------------------------------------------------- #
def worksheet_ffmpeg_command(
    music: Path | str,
    out: Path | str,
    cfg: Config,
    duration: float,
    loop_music: bool = False,
    voices: list[tuple[Path | str, float]] | None = None,
    music_volume: float = 0.14,
) -> list[str]:
    """Raw frames on stdin + music + delayed voice clips -> finished MP4."""
    reels = getattr(cfg, "reels", None)
    fps = max(24, min(60, int(getattr(reels, "fps", 30) or 30)))
    w, h = _canvas_size(cfg)
    fade_out = max(0.0, duration - 1.5)
    voices = list(voices or [])
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
    ]
    if loop_music:
        cmd += ["-stream_loop", "-1"]
    cmd += ["-i", str(music)]
    for wav, _start in voices:
        cmd += ["-i", str(wav)]

    mv = max(0.0, min(1.0, float(music_volume)))
    filters = [
        f"[1:a]volume={mv:.3f},atrim=duration={duration:.3f},aresample=48000,"
        "aformat=sample_fmts=fltp:channel_layouts=stereo,"
        "afade=t=in:st=0:d=0.8,"
        f"afade=t=out:st={fade_out:.3f}:d=1.5[music]"
    ]
    labels = ["[music]"]
    for i, (_wav, start) in enumerate(voices):
        ms = int(max(0.0, start) * 1000)
        filters.append(
            f"[{i + 2}:a]adelay={ms}|{ms},aresample=48000,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo[v{i}]"
        )
        labels.append(f"[v{i}]")
    if voices:
        filters.append(
            "".join(labels)
            + f"amix=inputs={len(labels)}:duration=longest:normalize=0:"
            f"dropout_transition=0,atrim=duration={duration:.3f},"
            "alimiter=limit=0.95[a]"
        )
    else:
        filters.append("[music]alimiter=limit=0.95[a]")
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "0:v", "-map", "[a]",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(out),
    ]
    return cmd


def _watermark_strip(cfg: Config) -> Image.Image:
    """Small brand badge so the mark stays readable over scrolling text."""
    text = str(getattr(cfg, "watermark_text", "") or getattr(cfg, "page_name", "") or "")
    strip = _line_strip(text, _load_bold(24), 1.15)
    white = Image.new("RGBA", strip.size, (0, 0, 0, 0))
    white.paste((255, 255, 255, 235), (0, 0), strip)
    pad_x, pad_y = 22, 12
    badge = Image.new(
        "RGBA", (strip.width + 2 * pad_x, strip.height + 2 * pad_y), (0, 0, 0, 0)
    )
    draw = ImageDraw.Draw(badge)
    draw.rounded_rectangle(
        (0, 0, badge.width - 1, badge.height - 1),
        radius=badge.height // 2, fill=(18, 20, 22, 175),
    )
    badge.paste(white, (pad_x, pad_y), white)
    return badge


def build_worksheet_reel(
    record: dict,
    cfg: Config,
    out_path: Path | str,
    audio_override: Path | str | None = None,
) -> Path:
    """Render the scrolling-worksheet reel (optionally narrated)."""
    from . import reels as reels_mod

    started = time.time()
    reels_mod._tts_fallback = None  # fresh chance at Gemini TTS per reel
    # The worksheet scrolls the whole draft list, like the reference page.
    questions = parse_reel_questions(
        record, cfg, count=len(record.get("questions") or [])
    )
    reels = getattr(cfg, "reels", None)
    ws = _style_block(cfg)
    fps = max(24, min(60, int(getattr(reels, "fps", 30) or 30)))
    max_duration = float(getattr(reels, "max_duration", 90) or 90)
    w, h = _canvas_size(cfg)
    scroll_sec = float(ws.get("scroll_seconds", 2.2) or 2.2)
    write_min = float(ws.get("write_on_seconds", 1.8) or 1.8)
    voice_on = bool(ws.get("voice", True))

    title = str(record.get("series") or record.get("topic") or "English Quiz")
    sheet = build_worksheet(questions, title, cfg)
    offset = int(h * 0.22)
    stops = [0.0] + [
        float(max(0, min(sheet.max_scroll, qy - offset)))
        for qy in sheet.question_y[1:]
    ]

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = out_path.parent / f".worksheet-{out_path.stem}"
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)

    try:
        voices: list[tuple[Path, float]] = []
        if voice_on:
            n = len(questions)
            scripts = (
                [f"{title}. Can you get {n} out of {n}?"]
                + [question_script(q) for q in questions]
                + ["How many did you get right? Comment your score!"]
            )
            wavs = [synthesize_voice(scripts[0], work / "v0.wav", cfg)]
            first_was_gemini = reels_mod._tts_fallback is None
            for i, script in enumerate(scripts[1:], start=1):
                wavs.append(synthesize_voice(script, work / f"v{i}.wav", cfg))
            if first_was_gemini and reels_mod._tts_fallback == "say":
                # Quota hit mid-reel: redo every clip with the local voice so
                # one reel never mixes two narrators.
                log.info("Re-voicing all clips locally for a consistent narrator")
                wavs = [
                    synthesize_voice(script, work / f"v{i}.wav", cfg)
                    for i, script in enumerate(scripts)
                ]
            durs = [probe_duration(p) for p in wavs]
            plan, events = voiced_plan(
                stops, float(sheet.max_scroll),
                intro_dur=durs[0], question_durs=durs[1:-1], closing_dur=durs[-1],
                thinking_pause=float(ws.get("thinking_pause", 2.5) or 2.5),
                scroll=scroll_sec, write_on_min=write_min,
                max_duration=max_duration,
            )
            voices = [(wavs[idx], start) for start, idx in events]
            music_volume = float(ws.get("music_volume", 0.14) or 0.0)
        else:
            plan = scroll_plan(
                worksheet_waypoints(sheet, cfg),
                write_on=write_min,
                first_hold=float(ws.get("first_hold_seconds", 5.0) or 5.0),
                hold=float(ws.get("hold_seconds", 6.5) or 6.5),
                scroll=scroll_sec,
                end_hold=float(ws.get("end_hold_seconds", 4.5) or 4.5),
                max_duration=max_duration,
            )
            music_volume = 0.95
        total = plan_duration(plan)

        music_cfg = str(ws.get("music", "generated") or "generated")
        loop_music = False
        if audio_override and Path(audio_override).is_file():
            music_path, loop_music = Path(audio_override), True
        elif music_cfg not in {"generated", "auto", ""} and Path(music_cfg).is_file():
            music_path, loop_music = Path(music_cfg), True
        else:
            music_path = make_music_track(work / "music.wav", total + 0.25)

        background = (
            SimpleBackground(w, h)
            if str(ws.get("background", "simple") or "simple").lower()
            in {"simple", "clean", "plain", "white"}
            else WorksheetBackground(w, h)
        )
        watermark = _watermark_strip(cfg)
        # Bottom-right: text is left-aligned, so this corner stays clear longest.
        wm_pos = (w - watermark.width - int(w * 0.03), h - watermark.height - int(h * 0.02))
        first_lines = [ln for ln in sheet.lines if ln.y < h]
        per_line = plan[0].duration / max(1, len(first_lines))

        cmd = worksheet_ffmpeg_command(
            music_path, out_path, cfg, total, loop_music,
            voices=voices, music_volume=music_volume,
        )
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        assert proc.stdin is not None
        n_frames = max(1, int(round(total * fps)))
        prev_y = 0.0
        try:
            for i in range(n_frames):
                t = i / fps
                y = camera_y(plan, t)
                frame = background.frame(t)
                if t < plan[0].duration:
                    # Typewriter intro: lines write on left-to-right in order.
                    for idx, line in enumerate(first_lines):
                        p = (t - idx * per_line * 0.8) / (per_line * 1.6)
                        if p <= 0:
                            continue
                        strip = line.image
                        if p < 1:
                            strip = strip.crop((0, 0, max(1, int(strip.width * p)), strip.height))
                        frame.paste(strip, (line.x, line.y), strip)
                else:
                    iy = int(round(max(0, min(sheet.max_scroll, y))))
                    crop = sheet.sheet.crop((0, iy, w, iy + h))
                    speed = abs(y - prev_y)
                    if speed > 6:  # directional motion blur while panning
                        iy2 = int(round(max(0, min(sheet.max_scroll, y - speed * 0.6))))
                        crop2 = sheet.sheet.crop((0, iy2, w, iy2 + h))
                        crop = Image.blend(crop, crop2, 0.5)
                    frame.paste(crop, (0, 0), crop)
                frame.paste(watermark, wm_pos, watermark)
                proc.stdin.write(frame.tobytes())
                prev_y = y
            proc.stdin.close()
        except BrokenPipeError:
            pass
        stderr = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        rc = proc.wait(timeout=1800)
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed: {stderr.strip()[-1200:]}")
        log.info(
            "Worksheet reel rendered: %s (%.1fs, %s questions, voice=%s, %.1fs build)",
            out_path, total, len(questions), voice_on, time.time() - started,
        )
        return out_path
    finally:
        shutil.rmtree(work, ignore_errors=True)