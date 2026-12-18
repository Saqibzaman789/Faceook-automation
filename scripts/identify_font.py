"""Identify the reference font by matching OCR width/height ratios."""
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path

# Reference measurements from full-res OCR (1080x1920 frame)
SAMPLES = [
    ("Medical Terms", 631 / 98),
    ('1) What does "Insomnia" mean?', 762 / 67),
    ('2) What does "Hypertension" mean?', 852 / 70),
]

CANDIDATES = [
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
    ("/System/Library/Fonts/Helvetica.ttc", 1),  # Bold face index
    ("/System/Library/Fonts/SFNS.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Verdana Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Trebuchet MS Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Tahoma Bold.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Impact.ttf", 0),
    ("assets/fonts/AvenirNext.ttc", 2),
    ("/System/Library/Fonts/Supplemental/Futura.ttc", 1),
    ("/System/Library/Fonts/Supplemental/GillSans.ttc", 1),
    ("/Library/Fonts/Arial Unicode.ttf", 0),
]

print(f"{'font':55s} " + " ".join(f"s{i}" for i in range(len(SAMPLES))) + "  err")
for path, idx in CANDIDATES:
    p = Path(path)
    if not p.exists():
        continue
    try:
        font = ImageFont.truetype(str(p), 100, index=idx)
    except Exception as e:
        print(f"{path}: skip ({e})")
        continue
    ratios = []
    for text, _ in SAMPLES:
        bbox = font.getbbox(text)
        w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
        ratios.append(w / max(1, h))
    err = sum(abs(r - ref) / ref for r, (_, ref) in zip(ratios, SAMPLES)) / len(SAMPLES)
    name = f"{p.name}[{idx}]"
    print(f"{name:55s} " + " ".join(f"{r:5.2f}" for r in ratios) + f"  {err*100:5.1f}%")
print("\nreference ratios: " + " ".join(f"{r:5.2f}" for _, r in SAMPLES))