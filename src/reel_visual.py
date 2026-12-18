"""Cinematic 9:16 frame renderer for narrated quiz reels.

The old reel frames were a flat gradient with plain white boxes. This module
draws a layered "studio" look: a deep gradient with soft light blooms and
grain, a branded progress system, frosted option cards with proper shadows,
a dedicated correct-answer banner and a designed closing card.

All helpers are pure Pillow drawing - no network, no ffmpeg - so frames can be
unit-tested and previewed offline. The public entry point is
:func:`render_reel_frame`, which ``src.overlay.quiz_reel_frame`` delegates to.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def _canvas_size(cfg) -> tuple[int, int]:
    w, h = getattr(cfg, "image_size", (1080, 1920))
    if w / h > 9 / 16:
        w = int(h * 9 / 16)
    else:
        h = int(w * 16 / 9)
    return (w // 2) * 2, (h // 2) * 2


def _production(cfg) -> dict:
    reels = getattr(cfg, "reels", None)
    style = dict(getattr(reels, "style", {}) or {}) if reels is not None else {}
    block = style.get("production")
    return dict(block) if isinstance(block, dict) else {}


_BLANK_RE = re.compile(r"(?:_{2,}|\[\s*blank\s*\]|\(\s*blank\s*\)|\bblanks?\b)", re.I)
_BLANK_TOKEN = "________"


def _normalise_blanks(text: str) -> str:
    """Turn every blank marker into one predictable on-screen token."""
    return _BLANK_RE.sub(_BLANK_TOKEN, str(text or ""))


def blank_segments(text: str) -> list[tuple[bool, str]]:
    """Split text into ``(is_blank, chunk)`` parts for custom drawing."""
    parts = re.split(r"(_+)", _normalise_blanks(text))
    return [(part.startswith("_"), part) for part in parts if part]


def _draw_text_with_blanks(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font,
    fill,
    blank_fill,
) -> float:
    """Draw text, replacing blank markers with a clean horizontal rule.

    Returns the final x position so callers can chain segments if needed.
    """
    x, y = xy
    try:
        ascent, _descent = font.getmetrics()
    except Exception:  # pragma: no cover - bitmap fonts lack getmetrics
        ascent = int(getattr(font, "size", 32) * 0.8)
    rule_y = y + max(2, ascent - int(getattr(font, "size", 32) * 0.10))
    rule_h = max(3, int(getattr(font, "size", 32) * 0.055))

    for is_blank, chunk in blank_segments(text):
        if is_blank:
            width = draw.textlength(chunk, font=font)
            draw.rounded_rectangle(
                [x, rule_y, x + width, rule_y + rule_h],
                radius=rule_h / 2,
                fill=blank_fill,
            )
            x += width
        else:
            draw.text((x, y), chunk, font=font, fill=fill)
            x += draw.textlength(chunk, font=font)
    return x


def _star(cx: float, cy: float, outer: float, inner: float) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        radius = outer if i % 2 == 0 else inner
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return points


def _background(w: int, h: int, primary, accent, cinematic: bool) -> Image.Image:
    from .overlay import _mix

    top = _mix(primary, (4, 10, 26), 0.90 if cinematic else 0.88)
    bottom = _mix(primary, (1, 3, 10), 0.97 if cinematic else 0.95)
    img = Image.new("RGB", (w, h), bottom)
    draw = ImageDraw.Draw(img, "RGBA")
    for y in range(h):
        draw.line([(0, y), (w, y)], fill=(*_mix(top, bottom, y / max(1, h - 1)), 255))

    if not cinematic:
        return img

    # Two soft light blooms give the flat gradient real depth.
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.02, h * 0.05, w * 0.98, h * 0.62], fill=(*primary, 72))
    gd.ellipse([w * 0.48, h * 0.26, w * 1.12, h * 0.86], fill=(*accent, 24))
    img = Image.alpha_composite(img.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(120)))

    # Gentle vignette keeps the eye on the centre of the frame.
    edge = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(edge).rectangle(
        [0, 0, w - 1, h - 1], outline=(0, 0, 0, 145), width=max(8, int(w * 0.10))
    )
    img = Image.alpha_composite(img, edge.filter(ImageFilter.GaussianBlur(90)))

    # A whisper of film grain - invisible in a still, removes banding in video.
    grain = Image.effect_noise((w, h), 12).convert("RGBA")
    grain.putalpha(7)
    return Image.alpha_composite(img, grain)


def render_reel_frame(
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
    """Render one 9:16 reel frame and write it as JPEG.
    
    ``question`` is the normalised dict from ``src.reels.parse_reel_questions``.
    """
    from .overlay import (
        FACE_HEAVY, FACE_MEDIUM, _color, _fit_block, _fsize, _load_font,
        _mix, _wrap_text,
    )

    w, h = _canvas_size(cfg)
    prod = _production(cfg)
    cinematic = str(prod.get("visual", "cinematic") or "cinematic").lower() != "classic"

    brand = getattr(cfg, "brand_colors", []) or []
    primary = _color(brand[0] if brand else "#1877E8", (24, 119, 232))
    accent = _color(brand[2] if len(brand) > 2 else "#E5253B", (229, 37, 59))
    success = _color(brand[3] if len(brand) > 3 else "#28C840", (40, 200, 64))
    ink = _color(brand[5] if len(brand) > 5 else "#111111", (17, 24, 39))
    muted = _color(brand[6] if len(brand) > 6 else "#777777", (119, 119, 119))
    light = _mix(primary, (255, 255, 255), 0.72)
    font = (getattr(cfg, "overlay", {}) or {}).get("font")
    brand_name = str(getattr(cfg, "page_name", "") or "")
    opacity = float((getattr(cfg, "overlay", {}) or {}).get("watermark_opacity", 0.85) or 0.85)
    bottom_shade = _mix(primary, (1, 3, 10), 0.97)

    img = _background(w, h, primary, accent, cinematic)
    draw = ImageDraw.Draw(img, "RGBA")
    margin = int(w * 0.065)
    right = w - margin

    # ---------------------------------------------------------------- header
    f_brand = _load_font(max(20, int(w * 0.026)), font, index=FACE_HEAVY)
    if cinematic and prod.get("brand_mark", True):
        mark = int(w * 0.019)
        mx, my = margin, int(h * 0.052)
        draw.rounded_rectangle(
            [mx, my - mark / 2, mx + mark, my + mark / 2],
            radius=max(4, int(mark * 0.28)), fill=(*primary, 255),
        )
        draw.text((mx + mark + int(w * 0.018), my), brand_name.upper(),
                  font=f_brand, fill=(255, 255, 255, 240), anchor="lm")
    else:
        draw.text((margin, int(h * 0.045)), brand_name.upper(),
                  font=f_brand, fill=(255, 255, 255, 235))

    pill = [int(w * 0.735), int(h * 0.037), right, int(h * 0.075)]
    draw.rounded_rectangle(pill, radius=int(w * 0.019), fill=(255, 255, 255, 30),
                           outline=(255, 255, 255, 65), width=2)
    f_prog = _load_font(max(18, int(w * 0.024)), font, index=FACE_HEAVY)
    draw.text(((pill[0] + pill[2]) / 2, (pill[1] + pill[3]) / 2),
              f"Q{position:02d} / {total:02d}", font=f_prog,
              fill=(255, 255, 255, 255), anchor="mm")

    if cinematic and prod.get("progress_bar", True) and total > 0:
        bar_y = int(h * 0.094)
        bar_h = max(6, int(h * 0.0042))
        gap = int(w * 0.010)
        seg = (right - margin - gap * (total - 1)) / total
        for i in range(total):
            sx = margin + i * (seg + gap)
            colour = (*accent, 255) if i == position - 1 else (
                (*primary, 255) if i < position else (255, 255, 255, 48)
            )
            draw.rounded_rectangle([sx, bar_y, sx + seg, bar_y + bar_h],
                                   radius=bar_h / 2, fill=colour)

    # --------------------------------------------------------------- question
    if question:
        q_text = _normalise_blanks(str(question.get("question", "") or "").strip())
        if cinematic:
            f_kick = _load_font(max(18, int(w * 0.022)), font, index=FACE_HEAVY)
            draw.text((margin, int(h * 0.132)), f"QUESTION {position:02d}",
                      font=f_kick, fill=(*light, 255))
            q_top = int(h * 0.170)
        else:
            q_top = int(h * 0.145)

        f_q, q_lines = _fit_block(q_text, int(w * 0.052), font, draw,
                                  int(w * 0.87), 3, min_size=int(w * 0.032),
                                  index=FACE_HEAVY)
        y = q_top
        for line in q_lines:
            if cinematic:
                _draw_text_with_blanks(
                    draw, (margin + 2, y + 2), line, f_q,
                    (0, 0, 0, 130), (0, 0, 0, 130),
                )
            _draw_text_with_blanks(
                draw, (margin, y), line, f_q,
                (255, 255, 255, 255), (*light, 230),
            )
            y += int(_fsize(f_q, 40) * 1.20)
        if cinematic:
            draw.rounded_rectangle(
                [margin, y + int(h * 0.008), margin + int(w * 0.145),
                 y + int(h * 0.008) + max(4, int(h * 0.0032))],
                radius=4, fill=(*accent, 255),
            )

    # ---------------------------------------------------------------- options
    if question and question.get("options"):
        card_top = int(h * (0.335 if cinematic else 0.345))
        card_h = int(h * (0.095 if cinematic else 0.105))
        gap = int(h * (0.014 if cinematic else 0.016))
        correct = str(question.get("correct", "") or "").upper()

        boxes: list[list[int]] = []
        for idx in range(len(question["options"])):
            cy = card_top + idx * (card_h + gap)
            boxes.append([margin, cy, right, cy + card_h])

        if cinematic:
            shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            sd = ImageDraw.Draw(shadow)
            for box in boxes:
                sd.rounded_rectangle([box[0] + 5, box[1] + 11, box[2] + 5, box[3] + 11],
                                     radius=int(w * 0.027), fill=(0, 0, 0, 120))
            img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(18)))
            draw = ImageDraw.Draw(img, "RGBA")

        for idx, (label, text) in enumerate(question["options"]):
            box = boxes[idx]
            cy = box[1]
            is_correct = reveal and str(label).upper() == correct
            is_wrong = reveal and not is_correct

            if cinematic:
                fill = (*success, 58) if is_correct else (
                    (255, 255, 255, 14) if is_wrong else (255, 255, 255, 30)
                )
                outline = (*success, 215) if is_correct else (
                    (255, 255, 255, 30) if is_wrong else (255, 255, 255, 65)
                )
            else:
                fill = (232, 252, 238, 255) if is_correct else (
                    (222, 228, 236, 240) if is_wrong else (255, 255, 255, 245)
                )
                outline = None
            draw.rounded_rectangle(box, radius=int(w * 0.026), fill=fill,
                                   outline=outline, width=2)

            if cinematic:
                draw.rounded_rectangle(
                    [box[0], cy + int(card_h * 0.17), box[0] + max(5, int(w * 0.007)),
                     box[3] - int(card_h * 0.17)],
                    radius=4,
                    fill=(*success, 255) if is_correct else (
                        (*muted, 170) if is_wrong else (*primary, 225)
                    ),
                )

            ccx = box[0] + int(w * 0.082)
            ccy = cy + card_h / 2
            r = int(w * 0.033)
            if is_correct:
                draw.ellipse([ccx - r, ccy - r, ccx + r, ccy + r], fill=(*success, 255))
                if str((prod.get("correct_answer", "green_check"))).lower() not in {"none", "off", "plain"}:
                    s = int(r * 0.52)
                    draw.line([(ccx - s, ccy), (ccx - int(s * 0.18), ccy + int(s * 0.65)),
                               (ccx + s, ccy - int(s * 0.55))],
                              fill=(255, 255, 255, 255), width=max(4, int(w * 0.008)),
                              joint="curve")
            elif is_wrong:
                draw.ellipse([ccx - r, ccy - r, ccx + r, ccy + r],
                             fill=(*_mix(accent, muted, 0.45), 200))
                s = int(r * 0.42)
                draw.line([(ccx - s, ccy - s), (ccx + s, ccy + s)],
                          fill=(255, 255, 255, 230), width=max(3, int(w * 0.006)))
                draw.line([(ccx + s, ccy - s), (ccx - s, ccy + s)],
                          fill=(255, 255, 255, 230), width=max(3, int(w * 0.006)))
            else:
                draw.ellipse([ccx - r, ccy - r, ccx + r, ccy + r],
                             outline=(255, 255, 255, 190) if cinematic else (*accent, 255),
                             width=3)
                f_lbl = _load_font(max(22, int(w * 0.034)), font, index=FACE_HEAVY)
                draw.text((ccx, ccy), str(label), font=f_lbl,
                          fill=(255, 255, 255, 255) if cinematic else (*accent, 255),
                          anchor="mm")

            f_opt, opt_lines = _fit_block(_normalise_blanks(str(text)),
                                          int(w * 0.038), font, draw,
                                          int(w * 0.70), 2, min_size=int(w * 0.026),
                                          index=FACE_MEDIUM)
            if cinematic:
                colour = (232, 255, 240, 255) if is_correct else (
                    (*_mix(muted, (255, 255, 255), 0.45), 190) if is_wrong
                    else (255, 255, 255, 245)
                )
            else:
                colour = (*_mix(success, (0, 0, 0), 0.20), 255) if is_correct else (
                    (*_mix(muted, bottom_shade, 0.25), 255) if is_wrong else (*ink, 255)
                )
            oy = ccy - (len(opt_lines) * int(_fsize(f_opt, 36) * 1.12)) / 2
            for line in opt_lines:
                _draw_text_with_blanks(
                    draw, (box[0] + int(w * 0.145), oy), line, f_opt, colour,
                    (*success, 200) if is_correct else (*light, 210),
                )
                oy += int(_fsize(f_opt, 36) * 1.12)

        # ------------------------------------------------------- answer panel
        if reveal:
            banner_y = card_top + len(boxes) * (card_h + gap) + int(h * 0.006)
            banner_h = int(h * 0.060)
            if cinematic:
                draw.rounded_rectangle([margin, banner_y, right, banner_y + banner_h],
                                       radius=int(w * 0.020), fill=(*success, 215))
                f_b = _load_font(max(26, int(w * 0.036)), font, index=FACE_HEAVY)
                draw.text(((margin + right) / 2, banner_y + banner_h / 2),
                          f"CORRECT ANSWER  \u00b7  {correct}",
                          font=f_b, fill=(5, 34, 18, 255), anchor="mm")
            else:
                f_b = _load_font(max(26, int(w * 0.039)), font, index=FACE_HEAVY)
                draw.text((margin, banner_y),
                          f"Correct Answer: {correct}) {question.get('correct_text', '')}",
                          font=f_b, fill=(*success, 255))

            expl = str(question.get("explanation", "") or "")
            if expl:
                prefix = "Why? " if cinematic else "Explanation: "
                f_ex, ex_lines = _fit_block(
                    _normalise_blanks(prefix + expl), int(w * 0.030), font, draw,
                    int(w * 0.84), 3, min_size=int(w * 0.022),
                    index=FACE_MEDIUM,
                )
                ty = banner_y + banner_h + int(h * 0.016)
                if cinematic:
                    panel_h = int(_fsize(f_ex, 30) * 1.28 * len(ex_lines)) + int(h * 0.024)
                    draw.rounded_rectangle([margin, ty, right, ty + panel_h],
                                           radius=int(w * 0.018), fill=(3, 9, 22, 150),
                                           outline=(255, 255, 255, 38), width=2)
                    bx = margin + int(w * 0.030)
                    draw.rounded_rectangle([margin + 3, ty + int(panel_h * 0.16),
                                            margin + max(5, int(w * 0.006)),
                                            ty + panel_h - int(panel_h * 0.16)],
                                           radius=3, fill=(*primary, 255))
                else:
                    bx = margin
                for line in ex_lines:
                    _draw_text_with_blanks(
                        draw, (bx, ty + int(h * 0.008)), line, f_ex,
                        (208, 224, 246, 255) if cinematic else (205, 218, 236, 255),
                        (*primary, 210),
                    )
                    ty += int(_fsize(f_ex, 30) * 1.24)

    # ----------------------------------------------------------- intro/score
    if intro:
        cx = w / 2
        f_lock = _load_font(max(48, int(w * 0.080)), font, index=FACE_HEAVY)
        f_small = _load_font(max(22, int(w * 0.030)), font, index=FACE_MEDIUM)
        f_ready = _load_font(max(60, int(w * 0.095)), font, index=FACE_HEAVY)

        draw.polygon(_star(cx, int(h * 0.255), int(w * 0.045), int(w * 0.020)),
                     fill=(*accent, 255))
        draw.text((cx, int(h * 0.345)), brand_name.upper(), font=f_lock,
                  fill=(255, 255, 255, 255), anchor="mm")
        draw.rounded_rectangle(
            [int(w * 0.19), int(h * 0.405), int(w * 0.81), int(h * 0.465)],
            radius=int(w * 0.030), fill=(*primary, 220),
        )
        draw.text((cx, int(h * 0.435)), "DAILY ENGLISH QUIZ", font=f_small,
                  fill=(255, 255, 255, 255), anchor="mm")
        draw.text((cx, int(h * 0.525)), f"{total} questions  \u00b7  three choices each",
                  font=f_small, fill=(*light, 255), anchor="mm")
        draw.text((cx, int(h * 0.655)), "READY?", font=f_ready,
                  fill=(*accent, 255), anchor="mm")

    if score:
        cx = w / 2
        f_top = _load_font(max(38, int(w * 0.062)), font, index=FACE_HEAVY)
        f_sub = _load_font(max(26, int(w * 0.035)), font, index=FACE_MEDIUM)
        draw.text((cx, int(h * 0.300)), "HOW DID YOU DO?", font=f_top,
                  fill=(255, 255, 255, 255), anchor="mm")
        draw.text((cx, int(h * 0.375)), "Comment your score below", font=f_sub,
                  fill=(*light, 255), anchor="mm")

        chip_w = min(int(w * 0.14), int((right - margin) / max(1, total) - int(w * 0.02)))
        gap = int(w * 0.018)
        start_x = cx - (total * chip_w + (total - 1) * gap) / 2
        f_chip = _load_font(max(30, int(w * 0.045)), font, index=FACE_HEAVY)
        for i in range(total):
            x0 = start_x + i * (chip_w + gap)
            draw.rounded_rectangle([x0, int(h * 0.470), x0 + chip_w, int(h * 0.470) + chip_w],
                                   radius=int(w * 0.024), fill=(*primary, 220),
                                   outline=(255, 255, 255, 70), width=2)
            draw.text((x0 + chip_w / 2, int(h * 0.470) + chip_w / 2), str(i + 1),
                      font=f_chip, fill=(255, 255, 255, 255), anchor="mm")
        if cta:
            f_cta = _load_font(max(24, int(w * 0.032)), font, index=FACE_HEAVY)
            for line in _wrap_text(cta, f_cta, draw, int(w * 0.80), 2):
                draw.text((cx, int(h * 0.625)), line, font=f_cta,
                          fill=(255, 255, 255, 240), anchor="mm")
                break

    # ---------------------------------------------------------------- closing
    if closing:
        closing_cfg = dict(getattr(getattr(cfg, "reels", None), "style", {}) or {}).get("closing") or {}
        headline = str(closing_cfg.get("text") or "Well Done!")
        subtext = str(closing_cfg.get("subtext") or "")

        if cinematic:
            cx, cy = w / 2, int(h * 0.285)
            r = int(w * 0.080)
            draw.polygon(_star(cx, cy, r, r * 0.44), fill=(*accent, 255))
            draw.ellipse([cx - r * 0.20, cy - r * 0.20, cx + r * 0.20, cy + r * 0.20],
                         fill=(255, 255, 255, 235))
            head_top = int(h * 0.415)
        else:
            head_top = int(h * 0.34)

        f_head, head_lines = _fit_block(
            headline, max(50, int(w * 0.075)), font, draw, int(w * 0.84), 2,
            min_size=max(30, int(w * 0.050)), index=FACE_HEAVY,
        )
        hy = head_top
        for line in head_lines:
            if cinematic:
                draw.text((w / 2 + 2, hy + 2), line, font=f_head,
                          fill=(0, 0, 0, 120), anchor="mm")
            draw.text((w / 2, hy), line, font=f_head,
                      fill=(255, 255, 255, 255), anchor="mm")
            hy += int(_fsize(f_head, 60) * 1.15)

        f_sub = _load_font(max(28, int(w * 0.040)), font, index=FACE_MEDIUM)
        lines = _wrap_text(subtext or cta or "Follow and save for your daily English quiz.",
                           f_sub, draw, int(w * 0.82), 4)
        y = hy + int(h * 0.030)
        for line in lines:
            draw.text((w / 2, y), line, font=f_sub,
                      fill=(*light, 255), anchor="mm")
            y += int(w * 0.062)

        if cinematic and cta:
            f_cta = _load_font(max(24, int(w * 0.032)), font, index=FACE_HEAVY)
            cta_lines = _wrap_text(cta, f_cta, draw, int(w * 0.78), 2)
            pill_h = int(_fsize(f_cta, 32) * 1.45 * len(cta_lines)) + int(h * 0.022)
            py = y + int(h * 0.020)
            draw.rounded_rectangle([margin, py, right, py + pill_h],
                                   radius=int(w * 0.030), fill=(*primary, 235))
            cy2 = py + pill_h / 2
            for line in cta_lines:
                draw.text((w / 2, cy2), line, font=f_cta,
                          fill=(255, 255, 255, 255), anchor="mm")
                cy2 += int(_fsize(f_cta, 32) * 1.35)

    # ------------------------------------------------------------- watermark
    wm = _mix((255, 255, 255), bottom_shade, 1.0 - opacity)
    f_wm = _load_font(max(18, int(w * 0.023)), font, index=FACE_MEDIUM)
    draw.text((w / 2, int(h * 0.905)), brand_name.upper(), font=f_wm,
              fill=(*wm, 220), anchor="mm")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, "JPEG", quality=94, subsampling=0, optimize=True)
    return out_path
