"""Unit test for tools/chart_layers.py and the wipe build spec (no Keynote, no CODE V):
python3 test/test_chart_layers.py"""
import os
import sys
import tempfile

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import chart_layers as CL  # noqa: E402
from keynote_mcp import builds as B  # noqa: E402


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL " + msg)
    print("ok  ", msg)


# A CODE V-like chart: white page, alice-blue / white stripes in the plot, grey grid, black axes with ticks
# hanging below, a red solid curve, a green dashed one, a black dotted reference line and a legend outside.
W, H = 800, 500
im = np.full((H, W, 3), 255, np.uint8)
L, T, R, Bm = 80, 40, 700, 440
for k, y0 in enumerate(range(T, Bm, 40)):
    if k % 2:
        im[y0:y0 + 40, L:R] = (240, 248, 255)
for x in range(L, R, 62):
    im[T:Bm, x] = (211, 211, 211)
for y in range(T, Bm, 40):
    im[y, L:R] = (211, 211, 211)
im[T:Bm + 6, L] = 0          # y axis runs past the x axis (tick)
im[Bm, L:R + 1] = 0          # x axis
for x in range(L, R + 1, 62):
    im[Bm:Bm + 6, x] = 0     # ticks below
xs = np.arange(L, R)
for x in xs:
    y = int(T + 30 + 300 * ((x - L) / (R - L)) ** 2)
    im[y - 1:y + 2, x] = (255, 0, 0)
    if (x // 10) % 2 == 0:
        y2 = int(T + 80 + 200 * ((x - L) / (R - L)))
        im[y2 - 1:y2 + 2, x] = (34, 139, 34)
    if x % 6 == 0:
        y3 = int(T + 10 + 380 * ((x - L) / (R - L)))
        im[y3:y3 + 2, x:x + 2] = (0, 0, 0)
im[200:206, 720:740] = (255, 0, 0)   # legend swatch, outside the plot
im[200:206, 745:790] = (0, 0, 0)     # legend "text"
src_im = im.copy()

with tempfile.TemporaryDirectory() as d:
    src = os.path.join(d, "chart.png")
    Image.fromarray(im).save(src)
    r = CL.split(src, os.path.join(d, "out"))
    check(r["plot"] == {"left": L, "top": T, "bottom": Bm, "right": R}, "plot box found from the axes (ticks below the x axis)")
    check(r["identical_when_stacked"], "base + curves == original")
    check(r["saturated_pixels_left_in_base"] == 0, "no coloured curve pixels left in the base")
    base = np.asarray(Image.open(r["files"]["base"]).convert("RGB"))
    cur = np.asarray(Image.open(r["files"]["curves"]))
    check((base[T + 20:T + 40, L + 1:R][:, :, :] != 0).all(axis=2).any(), "sanity: base has content")
    # every stripe row is uniform again, apart from the grid columns and the black reference dots
    row = base[T + 45, L + 1:R]
    grid = np.zeros(R - L - 1, bool)
    grid[[x - L - 1 for x in range(L + 62, R, 62)]] = True
    black = (row.sum(1) < 300)
    check(((row == (240, 248, 255)).all(1) | grid | black).all(), "stripes rebuilt under the curves")
    check(tuple(base[200, 730]) == (255, 0, 0) and cur[200, 730, 3] == 0, "legend outside the plot stays in the base")
    check(cur[..., 3].sum() > 0 and (cur[..., 3] > 0).sum() == r["curve_pixels"], "curve layer holds the curve pixels")
    dots_in_base = (np.asarray(Image.open(r["files"]["base"]).convert("L"))[T + 2:Bm - 1, L + 3:R - 1] < 100).sum()
    rb = CL.split(src, os.path.join(d, "outb"), black=True)
    dots_left = (np.asarray(Image.open(rb["files"]["base"]).convert("L"))[T + 2:Bm - 1, L + 3:R - 1] < 100).sum()
    check(dots_in_base > 0 and dots_left == 0 and rb["identical_when_stacked"], "--black moves the dotted reference line into the layer")
    rl = CL.split(src, os.path.join(d, "outl"), plot=[L, T, R, Bm], legend=[L + 10, T + 300, L + 200, T + 390])
    lg = np.asarray(Image.open(rl["files"]["legend"]))
    check(rl["identical_when_stacked"] and lg[T + 300:T + 390, L + 10:L + 200, 3].all() and lg[..., 3].sum() // 255 == 190 * 90,
          "--plot / --legend: the legend box becomes its own layer")

# the wipe spec for add_builds
s = B.normalize({"slide": 3, "item": 5, "effect": "wipe"})
check(s["effect"] == "wipe" and s["duration"] == 3.0 and B.EFFECTS["wipe"] == "apple:wipe" and B.WIPE_LEFT_TO_RIGHT == 11,
      "add_builds wipe: apple:wipe, left to right, 3 s by default")
check(B.normalize({"slide": 1, "item": 1, "effect": "擦除"})["effect"] == "wipe", "擦除 is an alias")
check(B.normalize({"slide": 1, "item": 1, "effect": "fade_move"})["duration"] == 1.5
      and B.normalize({"slide": 1, "item": 1})["duration"] == 2.0, "old defaults unchanged")
print("all chart_layers tests passed")
