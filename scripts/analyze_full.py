"""Deep analysis of full-res reference frames: exact colors, layout, highlights."""
from PIL import Image
from pathlib import Path
from collections import Counter

def hexc(c): return "#%02X%02X%02X" % tuple(c[:3])

def region_stats(im, box, label):
    x0,y0,x1,y1 = box
    r = im.crop(box).convert("RGB")
    px = list(r.getdata())
    avg = tuple(sum(c[k] for c in px)//len(px) for k in range(3))
    cnt = Counter((p[0]//16*16,p[1]//16*16,p[2]//16*16) for p in px)
    top = ", ".join(f"{hexc(c)}:{n*100//len(px)}%" for c,n in cnt.most_common(4))
    print(f"  {label:28s} avg={hexc(avg)}  top=[{top}]")

for name in ["full_t00","full_t19","full_t55","full_t72"]:
    p = Path(f"reference/{name}.png")
    if not p.exists(): continue
    im = Image.open(p).convert("RGB")
    w,h = im.size
    print(f"\n=== {name} {w}x{h} ===")
    # Background samples (away from text): corners & mid-right margin
    region_stats(im,(0,0,w,60),"top strip")
    region_stats(im,(int(w*0.86),int(h*0.4),w,int(h*0.6)),"right margin mid")
    region_stats(im,(0,int(h*0.45),int(w*0.06),int(h*0.6)),"left margin mid")
    region_stats(im,(0,h-80,w,h),"bottom strip")
    # Find any saturated (non-gray) pixels = highlights / colored elements
    sat = Counter()
    for r,g,b in im.resize((w//3,h//3)).getdata():
        mx,mn = max(r,g,b),min(r,g,b)
        if mx-mn > 40 and mx > 60:  # colorful
            sat[(r//24*24,g//24*24,b//24*24)] += 1
    if sat:
        print("  COLORFUL pixels:", ", ".join(f"{hexc(c)}:{n}" for c,n in sat.most_common(10)))
    else:
        print("  COLORFUL pixels: none (grayscale design)")