"""Analyze reference reel thumbnails: palette + band layout (no vision needed)."""
from PIL import Image
from collections import Counter
from pathlib import Path

REF = Path("reference")

def hexc(c):
    return "#%02X%02X%02X" % tuple(c[:3])

for p in sorted(REF.glob("overnight-reel-*.jpg")):
    im = Image.open(p).convert("RGB")
    w, h = im.size
    print(f"\n=== {p.name} {w}x{h} ===")
    # dominant colors (quantized to 32-level buckets)
    small = im.resize((w // 4, h // 4))
    cnt = Counter()
    for r, g, b in small.getdata():
        cnt[(r // 24 * 24, g // 24 * 24, b // 24 * 24)] += 1
    total = sum(cnt.values())
    print("dominant:", ", ".join(f"{hexc(c)} {n*100//total}%" for c, n in cnt.most_common(8)))
    # horizontal bands
    bands = 12
    for i in range(bands):
        y0, y1 = h * i // bands, h * (i + 1) // bands
        region = im.crop((0, y0, w, y1))
        px = list(region.getdata())
        avg = tuple(sum(c[k] for c in px) // len(px) for k in range(3))
        # color variance proxy: mean abs deviation
        dev = sum(abs(c[0]-avg[0])+abs(c[1]-avg[1])+abs(c[2]-avg[2]) for c in px) // (len(px)*3)
        print(f"band y={y0:4d}-{y1:4d} avg={hexc(avg)} dev={dev}")
    # sample text pixels in known OCR boxes (title + first question) for ink color
    def ink_color(box):
        x, y, bw, bh = box
        region = im.crop((x, y, x + bw, y + bh))
        px = list(region.getdata())
        # darkest 10% = text ink
        px.sort(key=lambda c: sum(c))
        dark = px[: max(1, len(px) // 10)]
        avg = tuple(sum(c[k] for c in dark) // len(dark) for k in range(3))
        return hexc(avg)
    print("title ink ~", ink_color((74, 246, 250, 33)) if "thumb" in p.name else "n/a")