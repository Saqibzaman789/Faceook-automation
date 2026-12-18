"""Check if background is independent video layer + map green pixel shapes."""
from PIL import Image
import numpy as np

a = np.asarray(Image.open("reference/full_t19.png").convert("L"), dtype=float)
b = np.asarray(Image.open("reference/full_t55.png").convert("L"), dtype=float)
# right margin strip (no text there)
sa, sb = a[400:1500, 950:1080], b[400:1500, 950:1080]
corr = np.corrcoef(sa.ravel(), sb.ravel())[0, 1]
print(f"right-margin correlation t19 vs t55: {corr:.3f}")
# left white strip
sa, sb = a[400:1500, 10:60], b[400:1500, 10:60]
print(f"left-strip correlation: {np.corrcoef(sa.ravel(), sb.ravel())[0,1]:.3f}")

# ASCII map of green pixels in full_t55 (downsample 8x)
im = Image.open("reference/full_t55.png").convert("RGB")
w, h = im.size
print("\nGREEN map t55 (each char = 12x24 px, '#' = green):")
for y in range(0, h, 24):
    row = ""
    for x in range(0, w, 12):
        blk = im.crop((x, y, min(x+12,w), min(y+24,h)))
        px = list(blk.getdata())
        g = sum(1 for R,G,B in px if G>110 and R<90 and B<110 and G>R+50 and G>B+30)
        row += "#" if g > len(px)*0.3 else ("+" if g > 0 else ".")
    print(row)