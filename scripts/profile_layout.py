"""Horizontal color profiles to map the exact layout structure."""
from PIL import Image
from pathlib import Path

def hexc(c): return "#%02X%02X%02X" % tuple(c[:3])

im = Image.open("reference/full_t19.png").convert("RGB")
w, h = im.size
print(f"full_t19 {w}x{h}")
for y in [100, 300, 500, 700, 900, 1100, 1300, 1500, 1700, 1850]:
    row = im.crop((0, y, w, y + 8))
    px = list(row.getdata())
    prof = []
    for x in range(0, w, 40):
        seg = px[x * 8:(x + 40) * 8]
        if not seg: continue
        avg = tuple(sum(c[k] for c in seg) // len(seg) for k in range(3))
        prof.append(f"{x}:{hexc(avg)}")
    print(f"y={y:4d}  " + " ".join(prof))

# vertical profile at x=540 (center) and x=100 (left) and x=1000 (right)
print("\nvertical profiles:")
for x in [60, 200, 540, 900, 1020]:
    col = im.crop((x, 0, x + 8, h))
    px = list(col.getdata())
    prof = []
    for y in range(0, h, 120):
        seg = px[y * 8:(y + 120) * 8]
        if not seg: continue
        avg = tuple(sum(c[k] for c in seg) // len(seg) for k in range(3))
        prof.append(f"{y}:{hexc(avg)}")
    print(f"x={x:4d}  " + " ".join(prof))