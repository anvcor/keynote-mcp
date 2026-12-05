"""Cut a product photo out to a transparent PNG with PhotoCraft (open source, github.com/storytold/photocraft).

    python tools/cutout.py <photo> <out.png> [--mode auto|white|ai] [--seed x,y] [--max-side 3000]

  white  pure-white studio shot: magic wand from the four corners (+ --seed for enclosed white, e.g. inside a hood),
         expand 2 px, Color to Alpha (white) only inside that selection so white lettering and glass highlights stay,
         1 px defringe. (The 35之月 / 思锐 recipe, no Photoshop needed.)
  ai     any other background (event photos, leaks, the author's own shots on a backdrop): PhotoCraft
         layer.removeBackground (Select Subject). The canvas is padded first, because a subject touching the edge
         gets its rim sliced flat (思锐24 cover).
  object --rect x,y,w,h: PhotoCraft Object Selection inside a box around the product. For busy backgrounds
         (phone photos at a shop / show) where Select Subject keeps posters and boxes. A point does not separate a
         black lens from a black camera behind it; draw the box around what should stay.
  auto   white when all four corners are near white, else ai (look at the preview; if the background stayed, use --rect).
Then, for both: faint detached specks (alpha peak < 64, JPEG noise / soft shadow) are dropped, the result is trimmed,
and <out>_preview.jpg shows it on the deck background #2C2C2C — look at the rim and the mount there before using it.
PhotoCraft: KMCP_PHOTOCRAFT or E:\\PhotoCraft\\0.20.1\\photocraft-cli.exe.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
CLI = os.environ.get("KMCP_PHOTOCRAFT", r"E:\PhotoCraft\0.20.1\photocraft-cli.exe")
DECK_BG = (0x2C, 0x2C, 0x2C)


def corners_white(im, patch=12, level=242):
    a = np.asarray(im.convert("RGB"), dtype=np.int16)
    h, w = a.shape[:2]
    for y, x in ((0, 0), (0, w - patch), (h - patch, 0), (h - patch, w - patch)):
        p = a[y:y + patch, x:x + patch]
        if p.min() < level - 10 or p.mean() < level:
            return False
    return True


def run_pc(args):
    r = subprocess.run([CLI] + args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("photocraft-cli 失败：\n%s\n%s" % (r.stdout[-1500:], r.stderr[-1500:]))
    return r.stdout


def white_recipe(src, out, seeds, tolerance=8, threshold=0.10, expand=2):
    w, h = Image.open(src).size
    pts = [(2, 2), (w - 3, 2), (2, h - 3), (w - 3, h - 3)] + seeds
    cmd = ["run", src, "--cmd", "layer.new.layerFromBackground", "--params", json.dumps({"ifPresent": True})]
    for i, (x, y) in enumerate(pts):
        cmd += ["--cmd", "select.magicWand", "--params", json.dumps(
            {"x": x, "y": y, "tolerance": tolerance, "contiguous": True, "antiAlias": True, "mode": "replace" if i == 0 else "add"})]
    cmd += ["--cmd", "select.modify.expand", "--params", json.dumps({"radius": expand}),
            "--cmd", "filter.other.colorToAlpha", "--params", json.dumps({"color": "#ffffff", "transparencyThreshold": threshold, "opacityThreshold": 0.7}),
            "--cmd", "select.deselect",
            "--cmd", "layer.matting.defringe", "--params", json.dumps({"width": 1}),
            "--cmd", "image.trim", "--params", json.dumps({"basedOn": "transparent"}),
            "--out", out]
    run_pc(cmd)


def _trim_offset(stdout):
    for ln in stdout.splitlines():
        try:
            j = json.loads(ln)
        except ValueError:
            continue
        if j.get("command") == "image.trim" and isinstance(j.get("result"), dict):
            return j["result"].get("x", 0), j["result"].get("y", 0)
    return None


def fill_small_holes(out, src, offset, max_frac=0.005):
    """Object Selection leaves small enclosed holes (white lettering on a camera, a bright logo): put the source
    pixels back where a transparent region is fully enclosed by the product and smaller than max_frac of it."""
    from scipy import ndimage
    im = np.asarray(Image.open(out).convert("RGBA")).copy()
    solid = im[..., 3] > 0
    holes, n = ndimage.label(~solid & ndimage.binary_fill_holes(solid))
    if not n:
        return 0
    sizes = ndimage.sum(np.ones_like(holes), holes, index=np.arange(1, n + 1))
    small = np.flatnonzero(np.asarray(sizes) < max_frac * solid.sum()) + 1
    if not len(small):
        return 0
    s = np.asarray(Image.open(src).convert("RGB"))
    ox, oy = offset
    h, w = im.shape[:2]
    patch = s[oy:oy + h, ox:ox + w]
    m = np.isin(holes, small)
    im[m, :3] = patch[m]
    im[m, 3] = 255
    Image.fromarray(im, "RGBA").save(out)
    return int(len(small))


def object_recipe(src, out, rect):
    """Busy background (event / phone photos): PhotoCraft Object Selection inside a box drawn around the product.
    Select Subject alone keeps posters and boxes; a box tells it which object is meant."""
    so = run_pc(["run", src,
            "--cmd", "layer.new.layerFromBackground", "--params", json.dumps({"ifPresent": True}),
            "--cmd", "select.object", "--params", json.dumps({"rect": list(rect)}),
            "--cmd", "select.inverse",
            "--cmd", "edit.clear",
            "--cmd", "select.deselect",
            "--cmd", "image.trim", "--params", json.dumps({"basedOn": "transparent"}),
            "--out", out])
    off = _trim_offset(so)
    return fill_small_holes(out, src, off) if off else 0


def ai_recipe(src, out, pad_pct=8):
    run_pc(["run", src,
            "--cmd", "layer.new.layerFromBackground", "--params", json.dumps({"ifPresent": True}),
            "--cmd", "image.canvasSize", "--params", json.dumps({"width": 100 + 2 * pad_pct, "height": 100 + 2 * pad_pct,
                                                                 "units": "percent", "relative": False, "anchor": "center"}),
            "--cmd", "layer.removeBackground", "--params", json.dumps({"refine": True}),
            "--cmd", "image.trim", "--params", json.dumps({"basedOn": "transparent"}),
            "--out", out])


def clean(path, max_alpha=64):
    from scipy import ndimage
    im = np.asarray(Image.open(path).convert("RGBA")).copy()
    al = im[..., 3]
    lab, n = ndimage.label(al > 0, structure=np.ones((3, 3)))
    dropped = 0
    if n:
        peak = ndimage.maximum(al, lab, index=np.arange(1, n + 1))
        weak = np.flatnonzero(np.asarray(peak) < max_alpha) + 1
        drop = np.isin(lab, weak)
        im[drop] = 0
        dropped = len(weak)
    img = Image.fromarray(im, "RGBA")
    box = img.getchannel("A").getbbox()
    if not box:
        raise RuntimeError("抠完什么都没剩下：%s" % path)
    img = img.crop(box)
    img.save(path)
    return img, dropped


def preview(img, path, size=1400):
    bg = Image.new("RGB", (img.width + 80, img.height + 80), DECK_BG)
    bg.paste(img, (40, 40), img)
    bg.thumbnail((size, size))
    bg.save(path, quality=90)


def cutout(src, out, mode="auto", seeds=(), max_side=3000, rect=None):
    im = Image.open(src)
    if rect:
        mode = "object"
    elif mode == "auto":
        mode = "white" if corners_white(im) else "ai"
    work = src
    tmp = None
    filled = 0
    if mode == "ai" and max(im.size) > max_side:  # removeBackground is quick and good at ~3000 px
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False).name
        im2 = im.convert("RGB")
        im2.thumbnail((max_side, max_side), Image.LANCZOS)
        im2.save(tmp)
        work = tmp
    try:
        if mode == "white":
            white_recipe(work, out, list(seeds))
        elif mode == "object":
            filled = object_recipe(work, out, rect)
        else:
            ai_recipe(work, out)
    finally:
        if tmp:
            os.remove(tmp)
    img, dropped = clean(out)
    pv = os.path.splitext(out)[0] + "_preview.jpg"
    preview(img, pv)
    a = np.asarray(img.getchannel("A"))
    soft = float(((a > 0) & (a < 255)).sum()) / max(1, (a > 0).sum())
    return {"out": out, "mode": mode, "size": img.size, "dropped_specks": dropped, "filled_holes": filled, "preview": pv,
            "soft_edge_ratio": round(soft, 4)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--mode", choices=["auto", "white", "ai"], default="auto")
    ap.add_argument("--seed", action="append", default=[], help="extra magic-wand seed x,y (white mode), repeatable")
    ap.add_argument("--rect", help="x,y,w,h box around the product (source px): Object Selection for busy backgrounds")
    ap.add_argument("--max-side", type=int, default=3000)
    ap.add_argument("--overwrite", action="store_true")
    a = ap.parse_args()
    if os.path.exists(a.out) and not a.overwrite:
        sys.exit("已存在：%s（要覆盖加 --overwrite）" % a.out)
    seeds = [tuple(int(v) for v in s.split(",")) for s in a.seed]
    rect = [int(v) for v in a.rect.split(",")] if a.rect else None
    print(json.dumps(cutout(a.src, a.out, a.mode, seeds, a.max_side, rect), ensure_ascii=False))


if __name__ == "__main__":
    main()
