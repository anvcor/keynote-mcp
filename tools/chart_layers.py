"""Split a chart image into a base and a curve layer, so the curves can be wiped in on the slide.

    python3 tools/chart_layers.py CHART.png [CHART2.png ...] --out DIR [--black]
                                  [--plot x0,y0,x1,y1] [--legend x0,y0,x1,y1] [--sat 25] [--margin 8]

For every chart it writes, at the chart's own pixel size:
    <stem>_base.png     the chart with the curves taken out and the background rebuilt
                        (stripes, grid and axes come back exactly as they were next to the curve)
    <stem>_curves.png   the ORIGINAL curve pixels on a transparent canvas
    <stem>_legend.png   with --legend: the original pixels inside that box, transparent elsewhere
                        (the base then has the plain background there)
and checks that base + curves (+ legend) == the original, pixel for pixel. On the slide the base replaces the
chart image in place and each layer is added with exactly the same x / y / width / height, so they line up
whatever Keynote rounds the position to; then add_builds effect "wipe" (left to right, 3 s, on click) on the
curve layer. The method and timing are in MTF页规范.md (「曲线擦除动画」).

Which pixels are curves: everything inside the plot box whose colour is saturated (max - min of R, G, B over
--sat, default 25), grown by one pixel for the antialiased fringe. --black also takes dark neutral pixels
strictly inside the plot (a black dotted "Diff. Limit" in CODE V's MTF vs frequency chart). Text, grid lines,
axes and the CODE V logo are neutral or outside the box, so they stay in the base.

The plot box: by default the axes are found the CODE V way (the y axis is the longest dark vertical run in
the left third, the x axis the dark row at its lower end; works for MTF vs Field, MTF vs frequency and the
tolerance cumulative probability chart). For a dark chart (e.g. a matplotlib figure on #2C2C2C) give --plot.

How the background is rebuilt: every row gets a class (its most common colour across the plot, and whether it
lies inside the plot); a covered pixel takes the most common colour of its column among the uncovered rows of
the same class. Horizontal stripes, vertical grid lines, grid rows and the axes all fall out of that.

Needs numpy and Pillow (both in the system python3 user site on the Mac, and on the Windows box).
"""
import argparse
import json
import os
import sys
from collections import Counter

import numpy as np
from PIL import Image


def longest_run(v):
    best, start = (0, 0, 0), None
    for i, d in enumerate(list(v) + [False]):
        if d and start is None:
            start = i
        elif not d and start is not None:
            if i - start > best[0]:
                best = (i - start, start, i - 1)
            start = None
    return best


def bridge(v, gap=8):
    """Close gaps of up to `gap` pixels in a dark line (a curve drawn over the axis cuts it)."""
    v = np.asarray(v, bool).copy()
    idx = np.where(v)[0]
    for a, b in zip(idx[:-1], idx[1:]):
        if 1 < b - a <= gap + 1:
            v[a:b] = True
    return v


def find_axes(dark):
    """CODE V charts: (left x, top y, bottom y, right x) of the plot."""
    H, W = dark.shape
    dark = dark.copy()
    for x in range(W // 3):
        dark[:, x] = bridge(dark[:, x])
    runs = [longest_run(dark[:, x]) for x in range(W // 3)]
    ax = int(np.argmax([r[0] for r in runs]))
    length, top, ay = runs[ax]
    if length < H // 4:
        raise ValueError("找不到纵轴（没有足够长的深色竖线）；深色底的图请用 --plot 指定绘图区")
    # the x axis sits above the end of the y-axis run (ticks, and once bridged the "0" label, hang below it):
    # take the row near the end with the longest dark run to the right
    ay = max((longest_run(bridge(dark[y, ax:]))[0], y) for y in range(max(0, ay - 40), ay + 1))[1]
    right = ax + longest_run(bridge(dark[ay, ax:]))[2]
    if right - ax < W // 4:
        raise ValueError("找不到横轴；请用 --plot 指定绘图区")
    return ax, top, ay, right


def grow(mask, n=1):
    for _ in range(n):
        g = mask.copy()
        g[1:, :] |= mask[:-1, :]
        g[:-1, :] |= mask[1:, :]
        g[:, 1:] |= mask[:, :-1]
        g[:, :-1] |= mask[:, 1:]
        mask = g
    return mask


def rebuild(im, cover, x0, x1, top, bottom):
    """Background under `cover`, from the uncovered pixels of the same column in rows of the same class."""
    H = im.shape[0]
    key = {}
    for y in range(H):
        vals = [tuple(v) for v, m in zip(im[y, x0:x1], cover[y, x0:x1]) if not m]
        c = Counter(vals).most_common(1)[0][0] if vals else (255, 255, 255)
        key[y] = (top <= y <= bottom, c)
    rows = {}
    for y, k in key.items():
        rows.setdefault(k, []).append(y)
    base = im.copy()
    cache = {}
    for y, x in zip(*np.where(cover)):
        k = (x, key[y])
        if k not in cache:
            vals = [tuple(im[r, x]) for r in rows[key[y]] if not cover[r, x]]
            cache[k] = Counter(vals).most_common(1)[0][0] if vals else key[y][1]
        base[y, x] = cache[k]
    return base


def box_arg(s):
    v = [int(round(float(t))) for t in s.split(",")]
    if len(v) != 4 or v[2] <= v[0] or v[3] <= v[1]:
        raise argparse.ArgumentTypeError("要写成 x0,y0,x1,y1（像素，左上到右下）")
    return v


def split(path, out_dir, black=False, plot=None, legend=None, sat_min=25, margin=8):
    im = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    H, W, _ = im.shape
    luma = im.mean(2)
    if plot:
        ax, top, right, ay = plot
    else:
        ax, top, ay, right = find_axes(luma < 60)
    box = np.zeros((H, W), bool)
    box[max(0, top - margin):min(H, ay + margin + 1), max(0, ax - margin):min(W, right + margin + 1)] = True
    sat = im.max(2) - im.min(2)
    mask = (sat > sat_min) & box
    if black:
        inner = np.zeros((H, W), bool)
        inner[top + 2:ay - 1, ax + 3:right + 4] = True
        mask |= (luma < 150) & (sat <= sat_min) & inner
    mask = grow(mask) & box
    leg = None
    if legend:
        lx0, ly0, lx1, ly1 = legend
        leg = np.zeros((H, W), bool)
        leg[ly0:ly1, lx0:lx1] = True
        mask &= ~leg
    cover = mask | leg if leg is not None else mask
    base = rebuild(im, cover, ax + 3, right - 1, top, ay)

    stem = os.path.splitext(os.path.basename(path))[0]
    os.makedirs(out_dir, exist_ok=True)
    files = {"base": os.path.join(out_dir, stem + "_base.png"), "curves": os.path.join(out_dir, stem + "_curves.png")}
    Image.fromarray(base.astype(np.uint8)).save(files["base"])

    def layer(m, f):
        rgba = np.zeros((H, W, 4), np.uint8)
        rgba[..., :3] = im.astype(np.uint8)
        rgba[..., 3] = np.where(m, 255, 0)
        Image.fromarray(rgba).save(f)

    layer(mask, files["curves"])
    if leg is not None:
        files["legend"] = os.path.join(out_dir, stem + "_legend.png")
        layer(leg, files["legend"])
    comp = base.copy()
    comp[cover] = im[cover]
    left = int(((base.max(2) - base.min(2)) > 40)[box & ~(leg if leg is not None else False)].sum())
    return {"chart": path, "size": [W, H], "plot": {"left": int(ax), "top": int(top), "bottom": int(ay), "right": int(right)},
            "curve_pixels": int(mask.sum()), "identical_when_stacked": bool((comp == im).all()),
            "saturated_pixels_left_in_base": left, "files": files}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("charts", nargs="+")
    p.add_argument("--out", required=True, help="输出文件夹")
    p.add_argument("--black", action="store_true", help="绘图区里的黑色 / 深灰曲线也算（CODE V 的 Diff. Limit 点线）")
    p.add_argument("--plot", type=box_arg, help="绘图区 x0,y0,x1,y1（像素）；不给就按 CODE V 的坐标轴自动找")
    p.add_argument("--legend", type=box_arg, help="图例框 x0,y0,x1,y1：框里的原像素单独出一层（_legend.png）")
    p.add_argument("--sat", type=int, default=25, help="饱和度门槛，默认 25")
    p.add_argument("--margin", type=int, default=8, help="绘图区外扩多少像素（压在边上的标记点），默认 8")
    a = p.parse_args(argv)
    bad = 0
    for c in a.charts:
        r = split(c, a.out, a.black, a.plot, a.legend, a.sat, a.margin)
        print(json.dumps(r, ensure_ascii=False))
        bad += (not r["identical_when_stacked"]) or r["saturated_pixels_left_in_base"] > 0
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
