"""Locate colored highlights + audio speech/music detection."""
from PIL import Image
from pathlib import Path
import re

def hexc(c): return "#%02X%02X%02X" % tuple(c[:3])

# 1) Where are green/red pixels in t55 / t72?
for name in ["full_t55", "full_t72"]:
    im = Image.open(f"reference/{name}.png").convert("RGB")
    w, h = im.size
    greens, reds = [], []
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = im.getpixel((x, y))
            if g > 100 and g > r * 1.5 and g > b * 1.5:
                greens.append((x, y))
            if r > 100 and r > g * 1.6 and r > b * 1.6:
                reds.append((x, y))
    for label, pts in [("GREEN", greens), ("RED", reds)]:
        if pts:
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            print(f"{name} {label}: n={len(pts)*4} bbox=x[{min(xs)}-{max(xs)}] y[{min(ys)}-{max(ys)}]")
        else:
            print(f"{name} {label}: none")

# 2) Audio RMS per second
vals = []
t = None
for line in Path("reference/audio_rms.txt").read_text().splitlines():
    m = re.search(r"pts_time:([\d.]+)", line)
    if m: t = float(m.group(1))
    m = re.search(r"RMS_level=(-?[\d.]+)", line)
    if m and t is not None:
        vals.append((t, float(m.group(1))))
print("\nAudio RMS per 5s window (dB):")
for s in range(0, 75, 5):
    win = [v for tt, v in vals if s <= tt < s + 5]
    if win:
        print(f"  t={s:2d}-{s+5:2d}s  min={min(win):6.1f} avg={sum(win)/len(win):6.1f} max={max(win):6.1f}")