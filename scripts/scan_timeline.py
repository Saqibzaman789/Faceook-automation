"""Timeline scan for pure green/red marks + crop analysis."""
from PIL import Image
from pathlib import Path
import subprocess

REF = Path("reference")
FR = REF / "frames1s"
FR.mkdir(exist_ok=True)

# extract 1 fps small frames t=18..73
subprocess.run([
    "ffmpeg", "-hide_banner", "-loglevel", "error",
    "-ss", "18", "-i", str(REF / "overnight-medical-terms.mp4"),
    "-vf", "fps=1,scale=432:768", "-t", "56", str(FR / "s_%03d.jpg"),
], check=True)

def count_marks(im):
    g = r = 0
    gp, rp = [], []
    for y in range(im.height):
        for x in range(im.width):
            R, G, B = im.getpixel((x, y))
            if G > 110 and R < 90 and B < 110 and G > R + 50 and G > B + 30:
                g += 1; gp.append((x, y))
            if R > 130 and G < 80 and B < 80 and R > G + 70:
                r += 1; rp.append((x, y))
    return g, r, gp, rp

print("t(s)  green  red   green_bbox")
for p in sorted(FR.glob("s_*.jpg")):
    idx = int(p.stem.split("_")[1])
    t = 18 + idx - 1
    im = Image.open(p).convert("RGB")
    g, r, gp, rp = count_marks(im)
    bb = ""
    if gp:
        xs = [q[0] for q in gp]; ys = [q[1] for q in gp]
        bb = f"x[{min(xs)}-{max(xs)}] y[{min(ys)}-{max(ys)}]"
    if g or r:
        print(f"{t:3d}   {g:5d}  {r:5d}  {bb}")

# crop the green zone from full_t55 for detailed look
im = Image.open(REF / "full_t55.png").convert("RGB")
im.crop((560, 900, 960, 1700)).save(REF / "crop_t55_green.png")
im2 = Image.open(REF / "full_t72.png").convert("RGB")
im2.crop((100, 0, 1000, 1200)).save(REF / "crop_t72_red.png")
print("\ncrops saved")