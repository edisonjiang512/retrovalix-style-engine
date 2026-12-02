"""Side-by-side image: a reference frame (e.g. from the retrovalix video) next to this repo's dashboard screenshot.

usage: python scripts/make_compare.py REF_FRAME.png results/dashboard_v2_desk.png results/compare_retrovalix.png
Needs Pillow (not a runtime dependency of the desk): pip install pillow
"""
import sys

from PIL import Image, ImageDraw, ImageFont

ref, ours, out = sys.argv[1:4]
H, BAR = 1400, 46
a, b = Image.open(ref).convert("RGB"), Image.open(ours).convert("RGB")
a = a.resize((round(a.width * H / a.height), H), Image.LANCZOS)
b = b.resize((round(b.width * H / b.height), H), Image.LANCZOS)
gap = 14
img = Image.new("RGB", (a.width + b.width + gap, H + BAR), (6, 10, 18))
img.paste(a, (0, BAR))
img.paste(b, (a.width + gap, BAR))
d = ImageDraw.Draw(img)
try:
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 17)
except OSError:
    f = ImageFont.load_default()
d.text((12, 13), "REFERENCE: retrovalix Polymarket bot dashboard (video frame, 0:03)", fill=(61, 232, 168), font=f)
d.text((a.width + gap + 12, 13), "OURS: Trading Desk V2, SOXX -> SOXL replay (real backtest data)", fill=(53, 214, 255), font=f)
img.save(out)
print(out, img.size)
