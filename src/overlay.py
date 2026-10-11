"""Optional: draw a title/text onto the image with Pillow.

AI models garble text, so the image prompt says "no text". If you want the
key phrase baked in, draw it here: optional bar, auto-wrap, safe margins and a
small watermark. Colours/font/opacity come from config.yaml ``overlay``.
"""
from __future__ import annotations

import textwrap
import zlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "assets" / "fonts"

# Common font locations to try when assets/fonts is empty.
_FALLBACK_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

RGB = tuple[int, int, int]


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
        try:
            return ImageFont.truetype(p, size, index=idx)
        except Exception:
            continue
    return ImageFont.load_default()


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
        line_h = int(fnt.size * 1.22) if hasattr(fnt, "size") else int(W * 0.05)
        _draw_lines(draw, lines, fnt, W / 2, margin, line_h, (*tcol, 255))

    # --- centre: big key phrase on a rounded bar ---
    if center_text:
        fnt, lines = _fit_block(center_text, max(30, int(W * 0.085)), font, draw,
                                W - 2 * margin - int(W * 0.06), max_lines, min_size=26)
        line_h = int(fnt.size * 1.25) if hasattr(fnt, "size") else int(W * 0.1)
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
# Branded "lesson card": title (top) + description (middle) + page name (bottom)
# --------------------------------------------------------------------------- #
def _mix(a: RGB, b: RGB, t: float) -> RGB:
    return (int(a[0] + (b[0] - a[0]) * t),
            int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


def brand_palette(cfg, variant: str = "") -> tuple[RGB, RGB]:
    """(primary, accent) from config.yaml brand_colors, with safe defaults.

    ``variant`` (usually the post's format name) picks a subtle accent tint so
    different formats get a slightly different look while staying on-brand.
    """
    colors = getattr(cfg, "brand_colors", []) or []
    primary = _color(colors[0], (30, 58, 138)) if colors else (30, 58, 138)
    default_accent = _color(colors[1], (250, 204, 21)) if len(colors) > 1 else (250, 204, 21)
    if not variant:
        return primary, default_accent

    _VARIANTS = [
        (250, 204, 21),  # gold
        (86, 200, 255),  # sky
        (255, 159, 90),  # orange
        (255, 110, 130),  # rose
        (96, 225, 180),  # mint
        (178, 140, 255),  # violet
    ]
    idx = zlib.crc32(variant.encode("utf-8")) % len(_VARIANTS)
    return primary, _VARIANTS[idx]


def _variant_for(content=None, format_name: str = "", series: str = "") -> str:
    return format_name or series or ""


def brand_background(size: tuple[int, int], cfg, variant: str = "") -> Image.Image:
    """A richer designed brand background: diagonal gradient, glows, diagonal
    bands, dot-grid texture, accent top/bottom rules and a soft vignette."""
    W, H = size
    primary, accent = brand_palette(cfg, variant)
    top = _mix(primary, (255, 255, 255), 0.20)
    bottom = _mix(primary, (0, 0, 0), 0.66)

    img = Image.new("RGB", (W, H), top)
    draw = ImageDraw.Draw(img, "RGBA")
    for y in range(H):
        draw.line([(0, y), (W, y)], fill=_mix(top, bottom, y / max(1, H - 1)))

    # soft corner glows
    draw.ellipse((-W * 0.32, -H * 0.16, W * 0.62, H * 0.32), fill=(*accent, 30))
    draw.ellipse((W * 0.50, H * 0.68, W * 1.38, H * 1.16), fill=(*accent, 26))
    draw.ellipse((W * 0.62, -H * 0.08, W * 1.18, H * 0.22), fill=(255, 255, 255, 20))

    # diagonal translucent bands
    draw.polygon([(0, H * 0.60), (W, H * 0.38), (W, H * 0.47), (0, H * 0.69)],
                 fill=(255, 255, 255, 12))
    draw.polygon([(0, H * 0.24), (W, H * 0.07), (W, H * 0.11), (0, H * 0.28)],
                 fill=(*accent, 16))

    # dot-grid texture
    step = max(28, int(W * 0.05))
    r = max(1, int(W * 0.0022))
    for gx in range(int(W * 0.03), W, step):
        for gy in range(int(H * 0.03), H, step):
            draw.ellipse((gx - r, gy - r, gx + r, gy + r), fill=(255, 255, 255, 16))

    # vignette (darken edges)
    for i in range(6):
        a = 10 + i * 6
        inset = i * int(W * 0.02)
        draw.rectangle([inset, inset, W - inset, H - inset], outline=(0, 0, 0, a),
                       width=int(W * 0.02))

    # accent top / bottom rules
    draw.rectangle([0, 0, W, max(6, int(H * 0.010))], fill=(*accent, 255))
    draw.rectangle([0, H - max(6, int(H * 0.010)), W, H], fill=(*accent, 255))
    return img


def _centered(draw, cx, y, text, font, fill, stroke=0, stroke_fill=None, shadow=True):
    if shadow:
        draw.text((cx + 3, y + 3), text, font=font, fill=(0, 0, 0, 150), anchor="mm")
    kw = {}
    if stroke:
        kw = {"stroke_width": stroke, "stroke_fill": stroke_fill or (0, 0, 0, 170)}
    draw.text((cx, y), text, font=font, fill=fill, anchor="mm", **kw)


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
    """Render a professional branded card: kicker pill, bold title, dark
    high-contrast description panel, and a footer with the page name + tagline."""
    W, H = getattr(cfg, "image_size", (1080, 1350))
    primary, accent = brand_palette(cfg, variant)
    font = (getattr(cfg, "overlay", {}) or {}).get("font")
    page_name = page_name if page_name is not None else getattr(cfg, "page_name", "")
    tagline = tagline if tagline is not None else getattr(cfg, "tagline", "")
    cx = W / 2

    bg = Path(background) if background else None
    if bg and bg.exists():
        img = Image.open(bg).convert("RGB").resize((W, H))
        img = Image.blend(img, Image.new("RGB", (W, H), primary), 0.5)
    else:
        img = brand_background((W, H), cfg, variant)
    draw = ImageDraw.Draw(img, "RGBA")

    margin = int(W * 0.075)
    inner = W - 2 * margin
    dark = _mix(primary, (0, 0, 0), 0.70)

    # ---- kicker pill (series / format) ----
    y = int(H * 0.062)
    if kicker:
        kf = _load_font(int(W * 0.030), font, index=0)
        label = kicker.upper()
        tw = draw.textlength(label, font=kf)
        pad_x = int(W * 0.032)
        pill_w = tw + 2 * pad_x
        pill_h = int(W * 0.068)
        x0 = cx - pill_w / 2
        draw.rounded_rectangle([x0, y, cx + pill_w / 2, y + pill_h],
                               radius=pill_h // 2, fill=(*accent, 240))
        draw.text((cx, y + pill_h / 2 + 1), label, font=kf,
                  fill=_mix(dark, (0, 0, 0), 0.3), anchor="mm")
        y += pill_h + int(H * 0.030)

    # ---- title (bold, high contrast) ----
    if title:
        f_title, t_lines = _fit_block(title, int(W * 0.072), font, draw, inner, 3,
                                      min_size=34, index=8)
        lh = int(f_title.size * 1.16) if hasattr(f_title, "size") else int(W * 0.085)
        ty = y + lh / 2
        for line in t_lines:
            _centered(draw, cx, ty, line, f_title, (255, 255, 255, 255),
                      stroke=3, stroke_fill=(0, 0, 0, 175))
            ty += lh
        y += lh * len(t_lines) + int(H * 0.020)
        bar_w, bar_h = int(W * 0.16), max(6, int(W * 0.008))
        draw.rounded_rectangle([cx - bar_w / 2, y, cx + bar_w / 2, y + bar_h],
                               radius=bar_h // 2, fill=(*accent, 255))
        y += bar_h + int(H * 0.040)

    # ---- description panel (dark, high contrast) ----
    if description:
        pad = int(W * 0.045)
        f_desc, all_lines = _fit_paragraphs(
            description, int(W * 0.044), font, draw, inner - 2 * pad, 13,
            min_size=24, index=5,
        )
        lh = int(f_desc.size * 1.5) if hasattr(f_desc, "size") else int(W * 0.055)
        block_h = lh * len(all_lines)
        bottom_limit = H - int(H * 0.20)
        # never climb up into the title area (that caused overlap)
        if y + block_h + 2 * pad > bottom_limit:
            y = max(y, bottom_limit - block_h - 2 * pad)
        box = [margin, y, W - margin, y + block_h + 2 * pad]
        draw.rounded_rectangle(box, radius=int(W * 0.035),
                               fill=(*_mix(primary, (0, 0, 0), 0.72), 222))
        # accent left rule inside the panel
        draw.rounded_rectangle([margin + int(W * 0.012), y + pad,
                                margin + int(W * 0.012) + max(5, int(W * 0.007)),
                                y + pad + block_h],
                               radius=4, fill=(*accent, 255))
        tx = margin + pad
        ty = y + pad
        for line in all_lines:
            if line.strip():
                draw.text((tx + 1, ty + 1), line, font=f_desc, fill=(0, 0, 0, 160))
                draw.text((tx, ty), line, font=f_desc, fill=(255, 255, 255, 250))
                ty += lh
            else:
                ty += int(lh * 0.55)

    # ---- footer: page name + tagline ----
    ny = H - int(H * 0.115)
    if page_name:
        f_name, n_lines = _fit_block(page_name, int(W * 0.050), font, draw, inner, 1,
                                     min_size=24, index=0)
        nlh = int(f_name.size * 1.15) if hasattr(f_name, "size") else int(W * 0.058)
        _centered(draw, cx, ny + nlh / 2, n_lines[0], f_name, (255, 255, 255, 255),
                  stroke=2, stroke_fill=(0, 0, 0, 170))
        ny += nlh + int(H * 0.004)
        uw = int(W * 0.11)
        draw.rounded_rectangle([cx - uw / 2, ny, cx + uw / 2, ny + max(4, int(W * 0.005))],
                               radius=4, fill=(*accent, 255))
        ny += int(H * 0.016)
    if tagline:
        f_tag, g_lines = _fit_block(tagline, int(W * 0.026), font, draw, inner - int(W * 0.1),
                                    2, min_size=18, index=5)
        glh = int(f_tag.size * 1.3) if hasattr(f_tag, "size") else int(W * 0.035)
        gy = ny + glh / 2
        for line in g_lines:
            _centered(draw, cx, gy, line, f_tag, (255, 255, 255, 210), shadow=False)
            gy += glh

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "JPEG", quality=92)
    return out_path
