"""Draw the branded lesson card with Pillow.

The AI image models garble text, so the whole post image is rendered offline:
a modern gradient background, a bold title and a high-contrast white content
card whose layout adapts to the post format (wrong vs right, word card, quiz,
phrase card, grammar tip, speaking challenge...).

The card text comes from the LLM as ``card_description`` using simple
``LABEL: value`` lines (see ``src/content.py``). Anything unrecognised is still
rendered as clean paragraphs, so older posts keep working.
"""
from __future__ import annotations

import os
import re
import textwrap
import zlib
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(os.getenv("FB_APP_ROOT") or Path(__file__).resolve().parent.parent)
FONT_DIR = ROOT / "assets" / "fonts"

# Common font locations to try when assets/fonts is empty.
_FALLBACK_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

# Avenir Next face indexes inside the bundled .ttc collection.
FACE_REGULAR = 7
FACE_MEDIUM = 5
FACE_DEMI = 2
FACE_BOLD = 0
FACE_HEAVY = 8
FACE_ITALIC = 4

RGB = tuple[int, int, int]

INK = (17, 24, 39)
MUTED = (71, 85, 105)
RED = (220, 38, 38)
RED_BG = (254, 242, 242)
GREEN = (21, 128, 61)
GREEN_BG = (240, 253, 244)
AMBER = (180, 83, 9)
AMBER_BG = (255, 251, 235)


def _load_font(
    size: int, font: str | None = None, index: int = 0
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[tuple[str, int]] = []
    if font:
        fp = Path(font)
        if fp.is_absolute():
            candidates.append((str(fp), index))
        if "/" in font or "\\" in font:
            candidates.append((str(ROOT / font), index))  # e.g. assets/fonts/Poppins-Bold.ttf
        candidates.append((str(FONT_DIR / font), index))
        if not font.lower().endswith((".ttf", ".otf", ".ttc")):
            candidates.append((str(FONT_DIR / f"{font}.ttf"), index))
    # bundled brand font (Avenir Next in a .ttc collection); falls back below
    bundled = FONT_DIR / "AvenirNext.ttc"
    if bundled.exists():
        candidates.append((str(bundled), index))
    if FONT_DIR.exists():
        candidates.extend((str(p), 0) for p in sorted(FONT_DIR.glob("*.ttf")))
    candidates.extend((p, 0) for p in _FALLBACK_FONTS)
    for p, idx in candidates:
        # A face index only works for collections; retry the same file at 0.
        for try_idx in (idx, 0):
            try:
                return ImageFont.truetype(p, size, index=try_idx)
            except Exception:
                continue
    return ImageFont.load_default()


def _fsize(font, default: int = 0) -> int:
    return int(getattr(font, "size", default) or default)


def _color(value, default: RGB) -> RGB:
    """Parse '#RRGGBB' / [r,g,b] / 'r,g,b' into an (r,g,b) tuple."""
    if value is None:
        return default
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return (int(value[0]), int(value[1]), int(value[2]))
    s = str(value).strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            return default
    return default


def _opacity(value, default: int) -> int:
    """Accept 0-255 ints or 0.0-1.0 fractions (config uses 0.80 = 80%)."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if 0.0 <= f <= 1.0:
        f *= 255
    return max(0, min(255, int(f)))


def _mix(a: RGB, b: RGB, t: float) -> RGB:
    return (int(a[0] + (b[0] - a[0]) * t),
            int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


def _wrap_text(text: str, font, draw: ImageDraw.ImageDraw, max_width: int, max_lines: int) -> list[str]:
    words = (text or "").split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}".strip()
        bbox = draw.textbbox((0, 0), trial, font=font)
        if bbox[2] - bbox[0] <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines


def _fit_block(text: str, base_size: int, font, draw, max_width: int, max_lines: int,
               min_size: int = 20, index: int = 0):
    """Shrink the font until the wrapped text fits within ``max_lines``."""
    size = base_size
    while size > min_size:
        f = _load_font(size, font, index)
        lines = _wrap_text(text, f, draw, max_width, max_lines + 1)
        if len(lines) <= max_lines:
            return f, lines
        size = int(size * 0.9)
    f = _load_font(min_size, font, index)
    return f, _wrap_text(text, f, draw, max_width, max_lines)


def _wrap_paragraphs(text: str, font, draw, max_width: int, max_lines: int) -> list[str]:
    """Wrap text but keep explicit newlines/blank lines (good for numbered lists)."""
    out: list[str] = []
    for para in (text or "").split("\n"):
        if not para.strip():
            out.append("")
            continue
        out.extend(_wrap_text(para, font, draw, max_width, max_lines))
        if len(out) >= max_lines:
            break
    return out[:max_lines]


def _fit_paragraphs(text: str, base_size: int, font, draw, max_width: int, max_lines: int,
                    min_size: int = 20, index: int = 0):
    size = base_size
    while size > min_size:
        f = _load_font(size, font, index)
        lines = _wrap_paragraphs(text, f, draw, max_width, max_lines + 1)
        if len(lines) <= max_lines:
            return f, lines
        size = int(size * 0.9)
    f = _load_font(min_size, font, index)
    return f, _wrap_paragraphs(text, f, draw, max_width, max_lines)


def _draw_lines(draw, lines, font, cx, y, line_h, fill, shadow=True):
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        x = int(cx - lw / 2)
        if shadow:
            draw.text((x + 2, y + 2), line, font=font, fill=(0, 0, 0, 200))
        draw.text((x, y), line, font=font, fill=fill)
        y += line_h
    return y


def _centered(draw, cx, y, text, font, fill, stroke=0, stroke_fill=None, shadow=True):
    if shadow:
        draw.text((cx + 3, y + 3), text, font=font, fill=(0, 0, 0, 150), anchor="mm")
    kw = {}
    if stroke:
        kw = {"stroke_width": stroke, "stroke_fill": stroke_fill or (0, 0, 0, 170)}
    draw.text((cx, y), text, font=font, fill=fill, anchor="mm", **kw)


# --------------------------------------------------------------------------- #
# Legacy single-bar overlay (kept for backwards compatibility / other sites)
# --------------------------------------------------------------------------- #
def overlay_title(
    image_path: Path | str,
    text: str,
    out_path: Path | str | None = None,
    margin_ratio: float = 0.06,
    bar: bool = True,
    font: str | None = None,
    font_size_ratio: float = 0.055,
    max_lines: int = 4,
    text_color: tuple = (255, 255, 255),
    bar_color: tuple = (0, 0, 0),
    bar_opacity: int = 150,
    watermark: str | None = None,
    watermark_opacity: int = 130,
) -> Path:
    """Draw ``text`` near the bottom of the image, with an optional bar/watermark."""
    image_path = Path(image_path)
    out_path = Path(out_path) if out_path else image_path

    img = Image.open(image_path).convert("RGB")
    W, H = img.size
    draw = ImageDraw.Draw(img, "RGBA")

    tcol = _color(text_color, (255, 255, 255))
    bcol = _color(bar_color, (0, 0, 0))
    bopa = _opacity(bar_opacity, 150)

    font_size = max(24, int(W * font_size_ratio))
    fnt = _load_font(font_size, font)
    margin = int(W * margin_ratio)
    max_chars = max(10, int((W - 2 * margin) / (font_size * 0.55)))
    lines = textwrap.wrap(text.strip(), width=max_chars)[: max(1, int(max_lines))]

    if lines:
        line_h = int(font_size * 1.25)
        block_h = line_h * len(lines)
        padding = int(font_size * 0.6)
        bar_top = H - margin - block_h - 2 * padding
        if bar:
            draw.rectangle([(0, bar_top - padding), (W, H)], fill=(*bcol, bopa))

        y = bar_top
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=fnt)
            lw = bbox[2] - bbox[0]
            x = (W - lw) // 2
            draw.text((x + 2, y + 2), line, font=fnt, fill=(0, 0, 0, 200))
            draw.text((x, y), line, font=fnt, fill=(*tcol, 255))
            y += line_h

    if watermark:
        wf = _load_font(max(14, int(W * 0.022)), font)
        bbox = draw.textbbox((0, 0), watermark, font=wf)
        ww = bbox[2] - bbox[0]
        wx = W - ww - margin
        wy = margin // 2
        draw.text((wx + 1, wy + 1), watermark, font=wf, fill=(0, 0, 0, watermark_opacity))
        draw.text((wx, wy), watermark, font=wf, fill=(*tcol, watermark_opacity))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=90)
    return out_path


def overlay_card(
    image_path: Path | str,
    cfg,
    top_text: str = "",
    center_text: str = "",
    out_path: Path | str | None = None,
) -> Path:
    """Branded card: hook at the top, big key phrase in the centre, watermark corner."""
    image_path = Path(image_path)
    out_path = Path(out_path) if out_path else image_path

    o = getattr(cfg, "overlay", {}) or {}
    font = o.get("font")
    tcol = _color(o.get("text_color"), (255, 255, 255))
    bcol = _color(o.get("bar_color"), (30, 58, 138))
    bopa = _opacity(o.get("bar_opacity", 150), 150)
    max_lines = max(1, int(o.get("max_lines", 3)))

    wm = o.get("watermark")
    if isinstance(wm, str) and wm.strip():
        watermark = wm
    elif wm:
        watermark = getattr(cfg, "watermark_text", "") or None
    else:
        watermark = None

    img = Image.open(image_path).convert("RGB")
    W, H = img.size
    draw = ImageDraw.Draw(img, "RGBA")
    margin = int(W * 0.07)

    # --- top: hook ---
    if top_text:
        fnt, lines = _fit_block(top_text, max(22, int(W * 0.042)), font, draw,
                                W - 2 * margin, 3, min_size=20)
        line_h = int(_fsize(fnt, W * 0.05) * 1.22)
        _draw_lines(draw, lines, fnt, W / 2, margin, line_h, (*tcol, 255))

    # --- centre: big key phrase on a rounded bar ---
    if center_text:
        fnt, lines = _fit_block(center_text, max(30, int(W * 0.085)), font, draw,
                                W - 2 * margin - int(W * 0.06), max_lines, min_size=26)
        line_h = int(_fsize(fnt, W * 0.1) * 1.25)
        block_h = line_h * len(lines)
        pad = int(W * 0.035)
        top = int((H - block_h) / 2) - pad
        box = [margin - int(W * 0.02), top, W - margin + int(W * 0.02), top + block_h + 2 * pad]
        radius = max(18, int(W * 0.03))
        draw.rounded_rectangle(box, radius=radius, fill=(*bcol, bopa))
        _draw_lines(draw, lines, fnt, W / 2, top + pad, line_h, (*tcol, 255))

    # --- watermark: page name, bottom-right ---
    if watermark:
        wf = _load_font(max(14, int(W * 0.024)), font)
        bbox = draw.textbbox((0, 0), watermark, font=wf)
        wx = W - (bbox[2] - bbox[0]) - margin
        wy = H - margin
        draw.text((wx + 1, wy + 1), watermark, font=wf, fill=(0, 0, 0, 140))
        draw.text((wx, wy), watermark, font=wf, fill=(*tcol, 150))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=90)
    return out_path


def overlay_from_config(image_path: Path | str, text: str, cfg, out_path: Path | str | None = None) -> Path:
    """Apply the ``overlay`` section of config.yaml to an image."""
    o = getattr(cfg, "overlay", {}) or {}
    wm = o.get("watermark")
    if isinstance(wm, str) and wm.strip():
        watermark = wm
    elif wm:  # True -> use the brand watermark text
        watermark = getattr(cfg, "watermark_text", "") or None
    else:
        watermark = None
    return overlay_title(
        image_path,
        text,
        out_path=out_path,
        bar=bool(o.get("bar", True)),
        font=o.get("font"),
        max_lines=int(o.get("max_lines", 4)),
        text_color=o.get("text_color"),
        bar_color=o.get("bar_color"),
        bar_opacity=o.get("bar_opacity", 150),
        watermark=watermark,
    )


# --------------------------------------------------------------------------- #
# Brand palette + background
# --------------------------------------------------------------------------- #
def brand_palette(cfg, variant: str = "") -> tuple[RGB, RGB]:
    """(primary, accent) from config.yaml brand_colors, with safe defaults.

    ``variant`` (usually the post's format name) picks a subtle accent tint so
    different formats get a slightly different glow while staying on-brand.
    """
    colors = getattr(cfg, "brand_colors", []) or []
    primary = _color(colors[0], (30, 58, 138)) if colors else (30, 58, 138)
    default_accent = _color(colors[1], (250, 204, 21)) if len(colors) > 1 else (250, 204, 21)
    if not variant:
        return primary, default_accent

    _VARIANTS = [
        (250, 204, 21),   # gold
        (86, 200, 255),   # sky
        (255, 159, 90),   # orange
        (255, 110, 130),  # rose
        (96, 225, 180),   # mint
        (178, 140, 255),  # violet
    ]
    idx = zlib.crc32(variant.encode("utf-8")) % len(_VARIANTS)
    return primary, _VARIANTS[idx]


def _glow_layer(size, blobs, radius):
    """Soft light blobs (blurred) composited over the background."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for cx, cy, rx, ry, color in blobs:
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=color)
    return layer.filter(ImageFilter.GaussianBlur(radius))


def brand_background(size: tuple[int, int], cfg, variant: str = "") -> Image.Image:
    """Bold modern brand background: diagonal gradient, blurred glows, a
    translucent ribbon, dot-grid texture and crisp accent rules."""
    W, H = size
    primary, glow = brand_palette(cfg, variant)
    _, accent = brand_palette(cfg, "")
    top = _mix(primary, (255, 255, 255), 0.16)
    bottom = _mix(primary, (0, 0, 0), 0.74)

    img = Image.new("RGB", (W, H), top)
    draw = ImageDraw.Draw(img, "RGBA")
    for y in range(H):
        # diagonal feel: shift the gradient a little towards the right
        draw.line([(0, y), (W, y)], fill=_mix(top, bottom, y / max(1, H - 1)))

    glows = _glow_layer(
        (W, H),
        [
            (W * 0.86, H * 0.06, W * 0.42, H * 0.30, (*glow, 95)),
            (W * 0.10, H * 0.88, W * 0.46, H * 0.34, (*glow, 70)),
            (W * 0.55, H * 0.42, W * 0.55, H * 0.28, (255, 255, 255, 26)),
        ],
        radius=max(40, int(W * 0.10)),
    )
    img = Image.alpha_composite(img.convert("RGBA"), glows)
    draw = ImageDraw.Draw(img, "RGBA")

    # translucent diagonal ribbon
    draw.polygon(
        [(0, H * 0.58), (W, H * 0.30), (W, H * 0.39), (0, H * 0.67)],
        fill=(255, 255, 255, 14),
    )
    draw.polygon(
        [(0, H * 0.20), (W, H * 0.02), (W, H * 0.06), (0, H * 0.24)],
        fill=(*accent, 20),
    )

    # dot-grid texture
    step = max(30, int(W * 0.052))
    r = max(1, int(W * 0.0022))
    for gx in range(int(W * 0.025), W, step):
        for gy in range(int(H * 0.025), H, step):
            draw.ellipse((gx - r, gy - r, gx + r, gy + r), fill=(255, 255, 255, 22))

    # soft vignette
    for i in range(7):
        a = 8 + i * 6
        inset = i * int(W * 0.018)
        draw.rectangle([inset, inset, W - inset, H - inset], outline=(0, 0, 0, a),
                       width=int(W * 0.018))

    # crisp accent rules top / bottom
    draw.rectangle([0, 0, W, max(8, int(H * 0.008))], fill=(*accent, 255))
    draw.rectangle([0, H - max(8, int(H * 0.008)), W, H], fill=(*accent, 255))
    return img.convert("RGB")


def _tracked_text(draw, xy, text, font, fill, tracking=2):
    """Draw letter-spaced text (uppercase brand labels)."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + tracking
    return x


# --------------------------------------------------------------------------- #
# Card content parsing (LABEL: value -> typed blocks)
# --------------------------------------------------------------------------- #
@dataclass
class _Block:
    kind: str
    text: str = ""
    label: str = ""


_LABEL_RE = re.compile(r"^([A-Za-z][A-Za-z0-9 /&'-]{0,22})\s*[:\-–]\s*(.+)$")
_LEADING_JUNK = re.compile(r"^[\s*_`#>•·\-–—❌✅✔✖💡📌🎯🔑👉]+")
_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


def _clean_line(raw: str) -> str:
    line = (raw or "")
    # Strip markdown emphasis, but keep underscores used as fill-in blanks.
    line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
    line = re.sub(r"__(.+?)__", r"\1", line)
    line = line.replace("`", "")
    line = _LEADING_JUNK.sub("", line).strip()
    return line


def _label_kind(label: str, fmt: str) -> str:
    key = re.sub(r"\s*\d+\s*$", "", label.strip().lower())
    if key in {"wrong", "incorrect", "mistake", "don't say", "dont say", "not this"}:
        return "wrong"
    if key in {"right", "correct", "say", "say this", "instead"}:
        return "right"
    if key in {"why", "reason", "explanation", "rule", "note"}:
        return "note"
    if key in {"trap", "warning", "careful", "common trap"}:
        return "warn"
    if key in {"word", "key", "phrase", "expression", "product", "item", "new",
               "new arrival", "category", "animal", "habit"}:
        return "bigword"
    if key in {"meaning", "use", "when", "when to use", "point", "task", "definition",
               "price", "cost", "offer", "discount", "deal", "valid", "valid until",
               "how to order", "order", "contact", "location", "delivery", "details",
               "fabric", "material", "size", "color", "colour", "condition", "includes",
               "age", "duration", "benefit", "feature", "fact", "supplies", "supply"}:
        return "label"
    if key in {"example", "examples", "sample", "sample answer", "tip", "extra example"}:
        return "example"
    if key in {"synonym", "opposite", "similar", "also say"}:
        return "chip"
    if key in {"question", "fill in the blank", "fill the blank"}:
        return "question"
    if (fmt and "quiz" in fmt.lower()) and key in {
        "a", "b", "c", "d", "option a", "option b", "option c", "option d",
        "answer a", "answer b", "answer c", "answer d",
    }:
        return "option"
    if key in {"answer", "answers", "answer key", "correct answer", "correct answers"}:
        return "answer"
    if key in {"step", "steps"}:
        return "bullet"
    return "plain"


def _parse_blocks(text: str, fmt: str = "") -> list[_Block]:
    """Turn ``LABEL: value`` lines into typed blocks.

    Plain text (old drafts, fallback captions) becomes a lead + paragraphs so
    the card still looks designed instead of empty.
    """
    items: list[_Block] = []
    labelled = False
    for raw in (text or "").splitlines():
        line = _clean_line(raw)
        if not line:
            continue
        m = _LABEL_RE.match(line)
        if m:
            label = m.group(1).strip()
            value = _EMOJI.sub("", m.group(2)).strip()
            if not value:
                continue
            kind = _label_kind(label, fmt)
            if kind == "plain":
                # Unknown label: keep the whole line so nothing is lost.
                value = f"{label}: {value}"
            else:
                labelled = True
            items.append(_Block(kind=kind, text=value, label=label.upper()))
        else:
            items.append(_Block(kind="plain", text=_EMOJI.sub("", line).strip()))

    if not labelled:
        # No usable labels at all: first paragraph is the lead, rest is body.
        if items:
            items[0] = _Block(kind="lead", text=items[0].text)
        return items

    # The first unstructured line (usually the old hook) becomes the lead.
    if items and items[0].kind == "plain":
        items[0] = _Block(kind="lead", text=items[0].text)

    # Multi-question quizzes read much better with the options on one line
    # ("A. go    B. goes    C. going") than stacked one per row.
    if sum(1 for b in items if b.kind == "question") >= 2:
        items = _merge_inline_options(items)
    return items


def _merge_inline_options(items: list[_Block]) -> list[_Block]:
    out: list[_Block] = []
    pending: list[_Block] = []

    def flush() -> None:
        if not pending:
            return
        text = "     ".join(f"{b.label}. {b.text}" if b.label else b.text for b in pending)
        out.append(_Block(kind="options_line", text=text, label=""))
        pending.clear()

    for block in items:
        if block.kind == "option":
            pending.append(block)
            continue
        flush()
        out.append(block)
    flush()
    return out


# --------------------------------------------------------------------------- #
# Prepared blocks (font + wrapped lines + height) and rendering
# --------------------------------------------------------------------------- #
@dataclass
class _Prepared:
    kind: str
    font: ImageFont.ImageFont
    lines: list[str]
    line_h: int
    height: int
    text: str = ""
    label: str = ""
    label_font: ImageFont.ImageFont | None = None
    gap: int = 0
    box_h: int = 0
    chip_w: int = 0


def _prepare_blocks(
    blocks: list[_Block],
    inner_w: int,
    scale: float,
    font_path: str | None,
    draw: ImageDraw.ImageDraw,
) -> list[_Prepared]:
    out: list[_Prepared] = []
    gap = max(10, int(20 * scale))
    for b in blocks:
        kind = b.kind
        if kind == "bigword":
            f, lines = _fit_block(b.text, int(122 * scale), font_path, draw, inner_w, 2,
                                  min_size=int(52 * scale), index=FACE_HEAVY)
            lh = int(_fsize(f, 60) * 1.06)
            p = _Prepared(kind, f, lines, lh, len(lines) * lh + gap, text=b.text)
        elif kind == "lead":
            f, lines = _fit_block(b.text, int(46 * scale), font_path, draw, inner_w, 3,
                                  min_size=int(28 * scale), index=FACE_DEMI)
            lh = int(_fsize(f, 30) * 1.30)
            p = _Prepared(kind, f, lines, lh, len(lines) * lh + gap, text=b.text)
        elif kind == "label":
            lf = _load_font(max(16, int(22 * scale)), font_path, index=FACE_DEMI)
            f, lines = _fit_block(b.text, int(38 * scale), font_path, draw, inner_w, 3,
                                  min_size=int(22 * scale), index=FACE_MEDIUM)
            lh = int(_fsize(f, 26) * 1.34)
            label_h = int(_fsize(lf, 18) * 1.7)
            p = _Prepared(kind, f, lines, lh, label_h + len(lines) * lh + gap,
                          text=b.text, label=b.label, label_font=lf)
        elif kind == "example":
            f, lines = _fit_block(b.text, int(34 * scale), font_path, draw, inner_w - int(26 * scale), 4,
                                  min_size=int(21 * scale), index=FACE_ITALIC)
            lh = int(_fsize(f, 24) * 1.40)
            p = _Prepared(kind, f, lines, lh, max(int(38 * scale), len(lines) * lh) + gap, text=b.text)
        elif kind in {"note", "warn"}:
            lf = _load_font(max(16, int(22 * scale)), font_path, index=FACE_DEMI)
            f, lines = _fit_block(b.text, int(33 * scale), font_path, draw,
                                  inner_w - int(52 * scale), 4,
                                  min_size=int(21 * scale), index=FACE_MEDIUM)
            lh = int(_fsize(f, 23) * 1.38)
            pad = int(20 * scale)
            label_h = int(_fsize(lf, 18) * 1.7)
            p = _Prepared(kind, f, lines, lh, 2 * pad + label_h + len(lines) * lh + gap,
                          text=b.text, label=b.label or ("WHY" if kind == "note" else "WATCH OUT"),
                          label_font=lf)
        elif kind == "chip":
            size = max(18, int(29 * scale))
            text = f"{b.label.title() if b.label else 'Synonym'}: {b.text}"
            pad = int(22 * scale)
            while True:
                f = _load_font(size, font_path, index=FACE_DEMI)
                tw = int(draw.textlength(text, font=f))
                if tw + 2 * pad <= inner_w or size <= 16:
                    break
                size -= 2
            p = _Prepared(kind, f, [text], 0, int(54 * scale) + gap, text=text,
                          chip_w=tw + 2 * pad)
        elif kind == "question":
            f, lines = _fit_block(b.text, int(44 * scale), font_path, draw, inner_w, 3,
                                  min_size=int(27 * scale), index=FACE_DEMI)
            lh = int(_fsize(f, 30) * 1.30)
            p = _Prepared(kind, f, lines, lh, len(lines) * lh + gap, text=b.text)
        elif kind == "options_line":
            f, lines = _fit_block(b.text, int(35 * scale), font_path, draw, inner_w, 2,
                                  min_size=int(21 * scale), index=FACE_MEDIUM)
            lh = int(_fsize(f, 24) * 1.28)
            p = _Prepared(kind, f, lines, lh, len(lines) * lh + gap, text=b.text)
        elif kind == "option":
            f, lines = _fit_block(b.text, int(37 * scale), font_path, draw,
                                  inner_w - int(110 * scale), 2,
                                  min_size=int(23 * scale), index=FACE_MEDIUM)
            lh = int(_fsize(f, 25) * 1.20)
            box_h = max(int(66 * scale), len(lines) * lh + int(24 * scale))
            p = _Prepared(kind, f, lines, lh, box_h + int(12 * scale), text=b.text,
                          label=b.label, box_h=box_h)
        elif kind == "answer":
            lf = _load_font(max(16, int(22 * scale)), font_path, index=FACE_DEMI)
            f, lines = _fit_block(b.text, int(32 * scale), font_path, draw,
                                  inner_w - int(40 * scale), 2,
                                  min_size=int(20 * scale), index=FACE_DEMI)
            lh = int(_fsize(f, 22) * 1.30)
            pad = int(16 * scale)
            label_h = int(_fsize(lf, 18) * 1.6)
            p = _Prepared(kind, f, lines, lh,
                          label_h + len(lines) * lh + 2 * pad + gap,
                          text=b.text, label=b.label or "ANSWER", label_font=lf)
        elif kind in {"wrong", "right"}:
            f, lines = _fit_block(b.text, int(37 * scale), font_path, draw,
                                  inner_w - int(120 * scale), 3,
                                  min_size=int(22 * scale), index=FACE_DEMI)
            lh = int(_fsize(f, 25) * 1.26)
            icon = int(46 * scale)
            pad = int(20 * scale)
            box_h = max(icon, len(lines) * lh) + 2 * pad
            p = _Prepared(kind, f, lines, lh, box_h + gap, text=b.text,
                          label=b.label, box_h=box_h)
        elif kind == "bullet":
            f, lines = _fit_block(b.text, int(35 * scale), font_path, draw,
                                  inner_w - int(34 * scale), 4,
                                  min_size=int(21 * scale), index=FACE_MEDIUM)
            lh = int(_fsize(f, 24) * 1.38)
            p = _Prepared(kind, f, lines, lh, len(lines) * lh + gap, text=b.text)
        else:  # plain
            f, lines = _fit_block(b.text, int(35 * scale), font_path, draw, inner_w, 5,
                                  min_size=int(21 * scale), index=FACE_MEDIUM)
            lh = int(_fsize(f, 24) * 1.42)
            p = _Prepared(kind, f, lines, lh, len(lines) * lh + gap, text=b.text)
        out.append(p)
    return out


def _total_height(prepared: list[_Prepared]) -> int:
    return sum(p.height for p in prepared)


def _fit_blocks(blocks, inner_w, font_path, draw, avail):
    """Find the largest readable scale that fits, then trim overflow blocks."""
    prepared: list[_Prepared] = []
    for step in range(0, 31):  # 1.00 -> 0.40
        scale = 1.0 - step * 0.02
        prepared = _prepare_blocks(blocks, inner_w, scale, font_path, draw)
        if _total_height(prepared) <= avail:
            return prepared
    # Still too tall: drop the least important trailing blocks. Quiz questions,
    # options and the answer key are never dropped -- they are the post.
    droppable = {"example", "plain", "bullet", "chip"}
    while len(prepared) > 2 and _total_height(prepared) > avail:
        idx = next((i for i in range(len(prepared) - 1, -1, -1)
                    if prepared[i].kind in droppable), None)
        if idx is None:
            break
        prepared.pop(idx)
    return prepared


def _icon_badge(draw, cx, cy, r, kind, color):
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*color, 255))
    w = max(3, int(r * 0.16))
    if kind == "wrong":
        o = int(r * 0.42)
        draw.line([(cx - o, cy - o), (cx + o, cy + o)], fill=(255, 255, 255, 255), width=w)
        draw.line([(cx - o, cy + o), (cx + o, cy - o)], fill=(255, 255, 255, 255), width=w)
    else:
        o = int(r * 0.46)
        draw.line([(cx - o, cy), (cx - int(o * 0.15), cy + o)], fill=(255, 255, 255, 255), width=w)
        draw.line([(cx - int(o * 0.15), cy + o), (cx + o, cy - o)], fill=(255, 255, 255, 255), width=w)


def _draw_prepared(
    draw: ImageDraw.ImageDraw,
    prepared: list[_Prepared],
    x0: int,
    y: int,
    inner_w: int,
    accent: RGB,
    primary: RGB,
    extra_gap: int = 0,
):
    x1 = x0 + inner_w
    for idx, p in enumerate(prepared):
        k = p.kind
        if k == "bigword":
            cy = y
            for line in p.lines:
                bbox = draw.textbbox((0, 0), line, font=p.font)
                lw = bbox[2] - bbox[0]
                draw.text((x0 + (inner_w - lw) // 2, cy), line, font=p.font,
                          fill=(*primary, 255))
                cy += p.line_h
        elif k in {"lead", "question"}:
            cy = y
            color = primary if k == "lead" else INK
            for line in p.lines:
                draw.text((x0, cy), line, font=p.font, fill=(*color, 255))
                cy += p.line_h
        elif k == "label":
            lf = p.label_font
            _tracked_text(draw, (x0, y), p.label, lf, (*primary, 255), tracking=2)
            cy = y + int(_fsize(lf, 18) * 1.7)
            for line in p.lines:
                draw.text((x0, cy), line, font=p.font, fill=(*INK, 255))
                cy += p.line_h
        elif k == "example":
            bar_w = max(5, int(inner_w * 0.006))
            draw.rounded_rectangle([x0, y + 4, x0 + bar_w, y + p.height - p.gap - 4],
                                   radius=bar_w // 2, fill=(*accent, 255))
            cy = y
            tx = x0 + int(inner_w * 0.028)
            for line in p.lines:
                draw.text((tx, cy), line, font=p.font, fill=(*MUTED, 255))
                cy += p.line_h
        elif k in {"note", "warn"}:
            bg = (*AMBER_BG, 255) if k == "warn" else (*_mix(primary, (255, 255, 255), 0.90), 255)
            fg = AMBER if k == "warn" else primary
            pad = int(p.height * 0.12) if p.height else 18
            pad = max(14, min(26, pad))
            box = [x0, y, x1, y + p.height - p.gap]
            draw.rounded_rectangle(box, radius=int(inner_w * 0.022), fill=bg)
            draw.rounded_rectangle([x0, y, x0 + max(5, int(inner_w * 0.007)), box[3]],
                                   radius=3, fill=(*fg, 255))
            _tracked_text(draw, (x0 + int(inner_w * 0.035), y + pad - 4), p.label,
                          p.label_font, (*fg, 255), tracking=2)
            cy = y + pad + int(_fsize(p.label_font, 18) * 1.55)
            for line in p.lines:
                draw.text((x0 + int(inner_w * 0.035), cy), line, font=p.font, fill=(*INK, 255))
                cy += p.line_h
        elif k == "chip":
            h = p.height - p.gap
            draw.rounded_rectangle([x0, y, x0 + p.chip_w, y + h], radius=h // 2,
                                   fill=(*accent, 255))
            draw.text((x0 + int(h * 0.42), y + (h - _fsize(p.font, 24)) // 2 - 2),
                      p.text, font=p.font, fill=(*primary, 255))
        elif k == "options_line":
            cy = y
            for line in p.lines:
                draw.text((x0, cy), line, font=p.font, fill=(*INK, 255))
                cy += p.line_h
        elif k == "option":
            box = [x0, y, x1, y + p.box_h]
            draw.rounded_rectangle(box, radius=int(p.box_h * 0.28),
                                   fill=(*_mix(primary, (255, 255, 255), 0.95), 255),
                                   outline=(*_mix(primary, (255, 255, 255), 0.72), 255), width=2)
            r = int(p.box_h * 0.30)
            cx, cy = x0 + int(p.box_h * 0.50), y + p.box_h // 2
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*accent, 255))
            letter = (p.label or "?")[:1].upper()
            bbox = draw.textbbox((0, 0), letter, font=p.font)
            draw.text((cx - (bbox[2] - bbox[0]) / 2, cy - (bbox[3] - bbox[1]) / 2 - bbox[1]),
                      letter, font=p.font, fill=(*primary, 255))
            tx = cx + r + int(p.box_h * 0.28)
            ty = y + (p.box_h - len(p.lines) * p.line_h) // 2
            for line in p.lines:
                draw.text((tx, ty), line, font=p.font, fill=(*INK, 255))
                ty += p.line_h
        elif k == "answer":
            h = p.height - p.gap
            draw.rounded_rectangle([x0, y, x1, y + h], radius=int(h * 0.22),
                                   fill=(*GREEN_BG, 255))
            draw.rounded_rectangle([x0, y, x0 + max(5, int(inner_w * 0.007)), y + h],
                                   radius=3, fill=(*GREEN, 255))
            pad = int(h * 0.16)
            _tracked_text(draw, (x0 + int(inner_w * 0.030), y + pad), p.label or "ANSWER",
                          p.label_font, (*GREEN, 255), tracking=2)
            cy = y + pad + int(_fsize(p.label_font, 18) * 1.35)
            for line in p.lines:
                draw.text((x0 + int(inner_w * 0.030), cy), line, font=p.font,
                          fill=(*INK, 255))
                cy += p.line_h
        elif k in {"wrong", "right"}:
            bg = (*RED_BG, 255) if k == "wrong" else (*GREEN_BG, 255)
            fg = RED if k == "wrong" else GREEN
            box = [x0, y, x1, y + p.box_h]
            draw.rounded_rectangle(box, radius=int(inner_w * 0.026), fill=bg)
            icon_r = int(p.box_h * 0.20)
            icon_cx = x0 + int(p.box_h * 0.30)
            icon_cy = y + p.box_h // 2
            _icon_badge(draw, icon_cx, icon_cy, icon_r, k, fg)
            tx = icon_cx + icon_r + int(inner_w * 0.028)
            ty = y + (p.box_h - len(p.lines) * p.line_h) // 2
            for line in p.lines:
                draw.text((tx, ty), line, font=p.font, fill=(*INK, 255))
                ty += p.line_h
        elif k == "bullet":
            r = max(5, int(inner_w * 0.007))
            cy = y + p.line_h // 2
            draw.ellipse([x0, cy - r, x0 + 2 * r, cy + r], fill=(*accent, 255))
            tx = x0 + int(inner_w * 0.035)
            ty = y
            for line in p.lines:
                draw.text((tx, ty), line, font=p.font, fill=(*INK, 255))
                ty += p.line_h
        else:  # plain
            cy = y
            for line in p.lines:
                draw.text((x0, cy), line, font=p.font, fill=(*MUTED, 255))
                cy += p.line_h
        y += p.height
        if extra_gap and idx < len(prepared) - 1:
            y += extra_gap


# --------------------------------------------------------------------------- #
# Reel frames: one question at a time, with an answer-reveal state.
# The exact reference look is config-driven (``reels.style``) so it can be
# tuned without code changes once reference screenshots are supplied.
# --------------------------------------------------------------------------- #
def quiz_reel_frame(
    out_path: Path | str,
    cfg,
    *,
    question: dict | None = None,
    reveal: bool = False,
    cta: str = "",
    closing: bool = False,
    intro: bool = False,
    score: bool = False,
    position: int = 1,
    total: int = 5,
) -> Path:
    """Render one 9:16 frame for the narrated reel.

    ``question`` must be normalised by ``src.reels.parse_reel_questions``:
    ``number``, ``question``, ``options`` [(label, text)], ``correct``,
    ``correct_text`` and ``explanation``.

    The cinematic artwork lives in :mod:`src.reel_visual`; this wrapper keeps
    the historical import path stable for callers and tests.
    """
    from .reel_visual import render_reel_frame

    return render_reel_frame(
        out_path, cfg, question=question, reveal=reveal, cta=cta,
        closing=closing, intro=intro, score=score, position=position, total=total,
    )


# --------------------------------------------------------------------------- #
# Quiz worksheet card (reference style: white sheet, red option circles,
# green hand-drawn checks, small 3D-style illustrations on the right).
# --------------------------------------------------------------------------- #
def _parse_quiz_sheet(description: str) -> tuple[list[dict], dict[int, str]]:
    """Parse the numbered quiz card text into questions + an answer key."""
    questions: list[dict] = []
    answers: dict[int, str] = {}
    current: dict | None = None
    for raw in (description or "").splitlines():
        line = raw.strip()
        m = re.match(r"^QUESTION\s+(\d+)\s*[:\-–]\s*(.+)$", line, re.I)
        if m:
            current = {"n": int(m.group(1)), "question": m.group(2).strip(), "options": []}
            questions.append(current)
            continue
        m = re.match(r"^([A-H])\s*[:\-–]\s*(.+)$", line)
        if m and current is not None:
            current["options"].append((m.group(1).upper(), m.group(2).strip()))
            continue
        m = re.match(r"^ANSWER\s*[:\-–]\s*(.+)$", line, re.I)
        if m:
            for num, label in re.findall(r"(\d+)\s*-\s*([A-H])", m.group(1), re.I):
                answers[int(num)] = label.upper()
    return questions, answers


def _quiz_icon(draw, box, color, index: int) -> None:
    """Small friendly 3D-ish icon inside the right-hand illustration tile."""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = min(x1 - x0, y1 - y0) * 0.26
    # soft shadow
    draw.ellipse([cx - r + 4, cy - r + 8, cx + r + 4, cy + r + 8], fill=(0, 0, 0, 28))
    shapes = [
        lambda: draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*color, 255)),
        lambda: draw.rounded_rectangle([cx - r, cy - r, cx + r, cy + r],
                                       radius=int(r * 0.35), fill=(*color, 255)),
        lambda: draw.polygon([(cx, cy - r), (cx + r, cy + r), (cx - r, cy + r)],
                             fill=(*color, 255)),
        lambda: draw.rounded_rectangle([cx - r, cy - r * 0.6, cx + r, cy + r * 0.6],
                                       radius=int(r * 0.5), fill=(*color, 255)),
        lambda: draw.ellipse([cx - r, cy - r * 0.75, cx + r, cy + r * 0.75],
                             fill=(*color, 255)),
    ]
    shapes[index % len(shapes)]()
    # glossy highlight -> cheap 3D feel
    draw.ellipse([cx - r * 0.55, cy - r * 0.70, cx - r * 0.10, cy - r * 0.25],
                 fill=(255, 255, 255, 90))


def quiz_sheet_card(
    out_path: Path | str,
    cfg,
    title: str = "",
    description: str = "",
    page_name: str | None = None,
    tagline: str | None = None,
    variant: str = "",
    kicker: str = "",
) -> Path:
    """Render the reference-style white quiz worksheet with exact quiz text."""
    W, H = getattr(cfg, "image_size", (1080, 1920))
    img = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(img, "RGBA")

    brand = getattr(cfg, "brand_colors", []) or []
    primary = _color(brand[0] if brand else "#1877E8", (24, 119, 232))
    accent = _color(brand[2] if len(brand) > 2 else "#E5253B", (229, 37, 59))
    green = _color(brand[3] if len(brand) > 3 else "#28C840", (40, 200, 64))
    ink = _color(brand[5] if len(brand) > 5 else "#111111", (17, 17, 17))
    muted = _color(brand[6] if len(brand) > 6 else "#777777", (119, 119, 119))
    font = (getattr(cfg, "overlay", {}) or {}).get("font")
    page_name = page_name if page_name is not None else getattr(cfg, "page_name", "")
    questions, answers = _parse_quiz_sheet(description)

    # ---- header ----
    o = getattr(cfg, "overlay", {}) or {}
    header_label = str(o.get("header_text") or "").strip().upper()
    y = int(H * 0.045)
    if header_label:
        f_head = _load_font(max(16, int(W * 0.024)), font, index=FACE_DEMI)
        draw.text((W / 2, y - int(H * 0.024)), header_label, font=f_head,
                  fill=(*primary, 255), anchor="mm")
    f_en = _load_font(max(34, int(W * 0.082)), font, index=FACE_HEAVY)
    draw.text((W / 2, y + 3), "ENGLISH", font=f_en, fill=(*primary, 255), anchor="mm")
    f_title = _load_font(max(24, int(W * 0.050)), font, index=FACE_HEAVY)
    head = (title or kicker or "QUIZ").upper()
    draw.text((W / 2, y + int(W * 0.085)), head, font=f_title, fill=(*ink, 255), anchor="mm")
    underline_y = y + int(W * 0.140)
    draw.rounded_rectangle([W * 0.34, underline_y, W * 0.66, underline_y + max(5, int(W * 0.007))],
                           radius=4, fill=(*accent, 255))

    # ---- question rows ----
    top = int(H * 0.185)
    bottom = int(H * 0.930)
    row_h = (bottom - top) / max(1, len(questions) or 5)
    left_x = int(W * 0.055)
    left_w = int(W * 0.58)
    icon_x0, icon_x1 = int(W * 0.68), int(W * 0.945)
    icon_colors = [primary, (245, 158, 11), green, (139, 92, 246), accent]

    for idx, q in enumerate(questions or []):
        ry = top + idx * row_h
        if idx:
            draw.line([(left_x, ry - int(row_h * 0.04)), (W - left_x, ry - int(row_h * 0.04))],
                      fill=(225, 228, 233, 255), width=max(1, int(W * 0.0015)))

        fq = _load_font(max(20, int(W * 0.030)), font, index=FACE_DEMI)
        q_lines = _wrap_text(q["question"], fq, draw, left_w, 2)
        qy = ry + int(row_h * 0.02)
        for line in q_lines:
            draw.text((left_x, qy), line, font=fq, fill=(*ink, 255))
            qy += int(_fsize(fq, 26) * 1.24)

        labels = cfg.quiz_option_labels() if hasattr(cfg, "quiz_option_labels") else ["A", "B", "C"]
        r = max(8, int(W * 0.016))
        fopt = _load_font(max(16, int(W * 0.025)), font, index=FACE_MEDIUM)
        oy = qy + int(row_h * 0.03)
        for label, text in q["options"][: len(labels)]:
            cx = left_x + r + 4
            cy = oy + r
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*accent, 255))
            draw.text((cx, cy), label, font=fopt, fill=(255, 255, 255, 255), anchor="mm")
            tx = left_x + 2 * r + 16
            draw.text((tx, oy), text, font=fopt, fill=(*ink, 255))
            if answers.get(q["n"]) == label:
                check_x = tx + int(draw.textlength(text, font=fopt)) + int(W * 0.020)
                cy2 = oy + r
                s = int(W * 0.014)
                draw.line([(check_x - s, cy2), (check_x - int(s * 0.2), cy2 + int(s * 0.75)),
                           (check_x + s, cy2 - int(s * 0.65))],
                          fill=(*green, 255), width=max(4, int(W * 0.007)), joint="curve")
            oy += int(row_h * 0.20)

        # right-hand illustration tile
        tile = [icon_x0, ry + int(row_h * 0.08), icon_x1, ry + int(row_h * 0.90)]
        draw.rounded_rectangle([tile[0] + 5, tile[1] + 7, tile[2] + 5, tile[3] + 7],
                               radius=int(W * 0.025), fill=(0, 0, 0, 22))
        draw.rounded_rectangle(tile, radius=int(W * 0.025), fill=(247, 249, 252, 255))
        _quiz_icon(draw, (tile[0] + int(W * 0.03), tile[1] + int(W * 0.03),
                          tile[2] - int(W * 0.03), tile[3] - int(W * 0.03)),
                   icon_colors[idx % len(icon_colors)], idx)

    # ---- footer ----
    fy = int(H * 0.950)
    footer_brand = str(o.get("footer_brand") or page_name or "").strip()
    footer_text = str(o.get("footer_text") or tagline or "").strip()
    if footer_brand:
        fw = _load_font(max(18, int(W * 0.026)), font, index=FACE_MEDIUM)
        draw.text((W / 2, fy), footer_brand.upper(), font=fw, fill=(*muted, 255), anchor="mm")
    if footer_text:
        ft = _load_font(max(13, int(W * 0.017)), font, index=FACE_MEDIUM)
        draw.text((W / 2, fy + int(W * 0.035)), footer_text, font=ft,
                  fill=(*muted, 190), anchor="mm")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=94)
    return out_path


# --------------------------------------------------------------------------- #
# Branded "lesson card"
# --------------------------------------------------------------------------- #
def lesson_card(
    out_path: Path | str,
    cfg,
    title: str = "",
    description: str = "",
    page_name: str | None = None,
    tagline: str | None = None,
    background: Path | str | None = None,
    variant: str = "",
    kicker: str = "",
) -> Path:
    """Render a premium branded card: brand header, big title and a white
    content panel whose layout follows the post format."""
    W, H = getattr(cfg, "image_size", (1080, 1350))
    quiz_mode = "quiz" in str(variant or "").lower()
    sheet = (getattr(cfg, "overlay", {}) or {}).get("quiz_sheet", False)
    sheet_questions, _ = _parse_quiz_sheet(description)
    if quiz_mode and sheet and len(sheet_questions) >= 2:
        return quiz_sheet_card(
            out_path, cfg, title=title, description=description,
            page_name=page_name, tagline=tagline, variant=variant, kicker=kicker,
        )
    primary, _glow = brand_palette(cfg, variant)
    _, accent = brand_palette(cfg, "")
    font = (getattr(cfg, "overlay", {}) or {}).get("font")
    page_name = page_name if page_name is not None else getattr(cfg, "page_name", "")
    tagline = tagline if tagline is not None else getattr(cfg, "tagline", "")

    bg = Path(background) if background else None
    if bg and bg.exists():
        img = Image.open(bg).convert("RGB").resize((W, H))
        img = Image.blend(img, Image.new("RGB", (W, H), primary), 0.55)
    else:
        img = brand_background((W, H), cfg, variant)
    img = img.convert("RGBA")
    draw = ImageDraw.Draw(img, "RGBA")

    margin = int(W * 0.072)
    inner = W - 2 * margin

    # ---- header: brand wordmark (left) + series pill (right) ----
    y = int(H * 0.050)
    if page_name:
        f_brand = _load_font(max(20, int(W * 0.027)), font, index=FACE_DEMI)
        dot = max(8, int(W * 0.011))
        draw.rounded_rectangle([margin, y + dot, margin + dot * 2, y + dot * 3],
                               radius=dot, fill=(*accent, 255))
        _tracked_text(draw, (margin + dot * 3, y), page_name.upper(), f_brand,
                      (255, 255, 255, 235), tracking=max(1, int(W * 0.0035)))

    if kicker:
        f_kick = _load_font(max(17, int(W * 0.021)), font, index=FACE_DEMI)
        label = kicker.upper()
        tw = draw.textlength(label, font=f_kick)
        pad = int(W * 0.024)
        pill_h = int(W * 0.055)
        pill_w = tw + 2 * pad
        x0 = W - margin - pill_w
        draw.rounded_rectangle([x0, y - int(pill_h * 0.10), x0 + pill_w, y - int(pill_h * 0.10) + pill_h],
                               radius=pill_h // 2, fill=(*accent, 255))
        draw.text((x0 + pad, y - int(pill_h * 0.10) + (pill_h - _fsize(f_kick, 20)) // 2 - 2),
                  label, font=f_kick, fill=(*primary, 255))

    y += int(H * 0.060)

    # ---- big title (left aligned, editorial) ----
    if title:
        # Avoid repeating the series pill at the start of the title
        # ("Phrase of the Day: Hit the Nail..." -> "Hit the Nail...").
        if kicker:
            prefix = kicker.strip().lower() + ":"
            if title.strip().lower().startswith(prefix):
                title = title.strip()[len(prefix):].strip()
        f_title, t_lines = _fit_block(
            title,
            int(W * (0.062 if quiz_mode else 0.078)),
            font, draw, inner,
            2 if quiz_mode else 3,
            min_size=int(W * (0.042 if quiz_mode else 0.048)),
            index=FACE_HEAVY,
        )
        lh = int(_fsize(f_title, int(W * (0.062 if quiz_mode else 0.078))) * 1.10)
        for line in t_lines:
            draw.text((margin + 3, y + 3), line, font=f_title, fill=(0, 0, 0, 110))
            draw.text((margin, y), line, font=f_title, fill=(255, 255, 255, 255))
            y += lh
        y += int(H * 0.020)
        bar_w, bar_h = int(W * 0.17), max(7, int(W * 0.009))
        draw.rounded_rectangle([margin, y, margin + bar_w, y + bar_h],
                               radius=bar_h // 2, fill=(*accent, 255))
        dot_r = bar_h // 2
        draw.ellipse([margin + bar_w + int(W * 0.012) - dot_r, y,
                      margin + bar_w + int(W * 0.012) + dot_r, y + bar_h],
                     fill=(255, 255, 255, 120))
        y += bar_h + int(H * 0.028)

    # ---- content card ----
    footer_top = H - int(H * (0.100 if quiz_mode else 0.125))
    card_top = y
    card_bottom = footer_top - int(H * (0.018 if quiz_mode else 0.028))
    radius = int(W * 0.038)
    pad = int(W * (0.032 if quiz_mode else 0.046))
    content_pad_top = pad + int(W * (0.010 if quiz_mode else 0.020))

    # soft shadow under the panel
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([margin, card_top + int(H * 0.012), W - margin,
                          card_bottom + int(H * 0.012)],
                         radius=radius, fill=(0, 0, 0, 90))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(int(W * 0.025))))
    draw = ImageDraw.Draw(img, "RGBA")

    draw.rounded_rectangle([margin, card_top, W - margin, card_bottom],
                           radius=radius, fill=(255, 255, 255, 252))
    # accent tab at the top-left of the panel
    tab_w, tab_h = int(W * 0.075), max(6, int(W * 0.007))
    draw.rounded_rectangle([margin + pad, card_top + int(W * 0.026),
                            margin + pad + tab_w, card_top + int(W * 0.026) + tab_h],
                           radius=tab_h // 2, fill=(*accent, 255))

    content_x = margin + pad
    content_w = inner - 2 * pad
    avail = (card_bottom - card_top) - content_pad_top - pad

    fmt = variant or ""
    blocks = _parse_blocks(description, fmt)
    prepared = _fit_blocks(blocks, content_w, font, draw, avail) if blocks else []
    total = _total_height(prepared)
    # Distribute spare room as breathing space between blocks so the panel
    # never looks half-empty on short posts (quiz, phrase card, ...).
    extra_gap = 0
    if len(prepared) > 1 and total < avail:
        max_gap = int(W * (0.018 if quiz_mode else 0.048))
        extra_gap = min(max_gap, int((avail - total) / (len(prepared) - 1)))
        total += extra_gap * (len(prepared) - 1)
    start = card_top + content_pad_top
    if total < avail:
        start += int((avail - total) * 0.28)  # gentle optical centering

    if prepared:
        _draw_prepared(draw, prepared, content_x, start, content_w, accent, primary,
                       extra_gap=extra_gap)
    else:
        # Empty description: keep the card intentional with a short brand line.
        f_empty, e_lines = _fit_block(
            "Save this post. Practice one small step today.",
            int(W * 0.038), font, draw, content_w, 2, min_size=24, index=FACE_MEDIUM,
        )
        ey = card_top + (card_bottom - card_top) // 2 - int(_fsize(f_empty, 28) * 0.6)
        for line in e_lines:
            bbox = draw.textbbox((0, 0), line, font=f_empty)
            draw.text((content_x + (content_w - (bbox[2] - bbox[0])) // 2, ey),
                      line, font=f_empty, fill=(*MUTED, 255))
            ey += int(_fsize(f_empty, 28) * 1.4)

    # ---- footer: page name + tagline ----
    fy = footer_top + int(H * 0.012)
    if page_name:
        f_name = _load_font(max(20, int(W * 0.030)), font, index=FACE_DEMI)
        draw.text((margin, fy), page_name, font=f_name, fill=(255, 255, 255, 240))
        uw = int(W * 0.06)
        draw.rounded_rectangle([margin, fy + _fsize(f_name, 24) + int(H * 0.008),
                                margin + uw, fy + _fsize(f_name, 24) + int(H * 0.008) + max(4, int(W * 0.004))],
                               radius=4, fill=(*accent, 255))
    if tagline:
        f_tag = _load_font(max(16, int(W * 0.022)), font, index=FACE_MEDIUM)
        tw = draw.textlength(tagline, font=f_tag)
        draw.text((W - margin - tw, fy + int(H * 0.004)), tagline, font=f_tag,
                  fill=(255, 255, 255, 205))

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, "JPEG", quality=92)
    return out_path
