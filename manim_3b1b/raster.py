# -*- coding: utf-8 -*-
"""低分辨率标量场（地形、热图）在 4K 下的平滑放大。

来历：《光学设计方法史》12-09 出 4K 时写的 `animation\\odh_raster.py`，全片 7 处地形共用，2026-12-10 收进本目录。
作者看第三章 N-S03 的 4K：“景观图分辨率不够。有锯齿”。原做法是在 240 × 260 之类的格点上先分带、再用最近邻把图拉到画面上
（4K 下每格放大 4–6 倍），色带边界成了台阶。这里改成：

  1. 标量场按“这张图在当前渲染分辨率下占多少像素”放大：每个显示像素取 SS × SS 个子样本，在原格点上用三次样条插值
     （scipy RectBivariateSpline，kx = ky = 3，s = 0：插值样条，过每个原格点）。
     NaN（光线失败之类）单独处理：插值前用最近的有效值填上（不让 NaN 污染样条），另用掩膜（0/1 双线性插值、> 0.5 算 NaN）
     决定哪些子样本是 NaN，涂 nan_rgb。
  2. 放大之后再分带：分带规则、色标、颜色都由调用处传进来的 colorize(场值) 决定，和原来 image() 里的式子一字不改
     （包括原来 astype(uint8) 的截断，所以色带内部的颜色和原来逐位相同）。
  3. 抗锯齿：SS × SS 个子样本的颜色取平均（盒式滤波）再取整成 uint8，色带边界有 SS² + 1 级过渡。
  4. 出来的图和显示尺寸 1:1，ImageMobject 用双线性。

格点位置的约定（grid）：
  "edges"  样本在 linspace(lo, hi, n) 上、含两端，图的左 / 右（上 / 下）边就是 lo / hi——那一期的地形都是这样算的
           （export_doublet.landscape、scenes_u.terrain_grids），和画在上面的路径、点、约束曲线用的坐标映射（Land.P 等）一致。
           原来最近邻的画法把第 i 个样本画在第 i 格的中心，比真实位置往中间挪了最多半格；现在样本回到真实位置（边上最多差半格，约 3 px @4K）。
  "cells"  样本在格子中心（备用）。

缓存：RASTER_CACHE 环境变量指定的目录（默认 E:\\claude_cache\\manim_raster）下 <tag>_<宽>x<高>_<hash>.npy（uint8 RGB）。
hash 含场的全部数值、输出尺寸、SS、grid、nan_rgb，以及 colorize 在场值范围上的一条探测曲线（分带规则或颜色一改，hash 就变）。
prender 的几个进程同时算时各自写临时文件再 os.replace。

插值和重算对比（那一期的 `animation\\对时\\raster_fix_verify.py`）：双胶合地形三次样条插值 vs 4 倍加密重算，
在 4K 最大那张图的每个像素中心比带号，一致 99.998 %（谷底、陡坡处插值误差最大 0.024 个数量级，带宽 0.5），所以不用重算格点。

用法（场景里）：
    import raster as RZ
    def colorize(F):                                   # 原来 image() 里分带上色的式子原样搬过来
        t = np.clip((F - lo) / (hi - lo), 0, 1); band = np.floor(t * 12) / 12
        return np.stack([...], axis=-1)                # (..., 3)，0–255
    img = RZ.banded_image(F, (x0, x1, y0, y1), colorize, tag="doublet_land")
    self.add(img)
每帧现算、已经按显示像素逐点算好的场，用 aa_bands(s, band_rgb) 只做色带边界抗锯齿。
只为前后对比：环境变量 RASTER_LEGACY=1（旧名 ODH_RASTER_LEGACY=1 也认）时 banded_image 退回原格点分带 + 最近邻。
"""
import hashlib
import os

import numpy as np

VERSION = "1"
CACHE_DIR = os.environ.get("RASTER_CACHE", r"E:\claude_cache\manim_raster")
SS = 4                      # 每个显示像素 SS × SS 个子样本


def px_per_unit():
    """当前渲染分辨率下每个 manim 单位多少像素（4K：3840 / 14.222 = 270）。"""
    from manim import config
    return config.pixel_width / config.frame_width


def display_px(w_units, h_units, k=None):
    """画面上 w × h（manim 单位）的图在当前渲染分辨率下的像素数。"""
    k = px_per_unit() if k is None else k
    return max(2, int(round(w_units * k))), max(2, int(round(h_units * k)))


def _coords(n_src, n_out, grid):
    t = (np.arange(n_out) + 0.5) / n_out                 # 输出像素（子样本）中心，0–1
    if grid == "edges":
        return t * (n_src - 1)
    if grid == "cells":
        return np.clip(t * n_src - 0.5, 0.0, n_src - 1.0)
    raise ValueError(grid)


def _fill_nan(F):
    M = np.isnan(F)
    if not M.any():
        return F, None
    if M.all():
        raise ValueError("field is all NaN")
    from scipy import ndimage
    idx = ndimage.distance_transform_edt(M, return_distances=False, return_indices=True)
    return F[tuple(idx)], M.astype(float)


def smooth_banded(F, out_w, out_h, colorize, grid="edges", ss=SS, nan_rgb=(0, 0, 0), chunk=64):
    """F：二维标量场（第 0 行 = 画面最上面一行）。返回 (out_h, out_w, 3) uint8：三次样条放大到 out × ss，colorize 分带上色，ss × ss 平均。"""
    from scipy.interpolate import RectBivariateSpline
    F = np.asarray(F, float)
    ny, nx = F.shape
    Ff, Mf = _fill_nan(F)
    iy, ix = np.arange(ny, dtype=float), np.arange(nx, dtype=float)
    spl = RectBivariateSpline(iy, ix, Ff, kx=3, ky=3, s=0)
    mspl = RectBivariateSpline(iy, ix, Mf, kx=1, ky=1, s=0) if Mf is not None else None
    xs = _coords(nx, out_w * ss, grid)
    ys = _coords(ny, out_h * ss, grid)
    nan_rgb = np.asarray(nan_rgb, float)
    out = np.empty((out_h, out_w, 3), np.float64)
    for r0 in range(0, out_h, chunk):
        r1 = min(out_h, r0 + chunk)
        yy = ys[r0 * ss:r1 * ss]
        G = spl(yy, xs)
        rgb = np.array(colorize(G), dtype=float)
        assert rgb.shape == G.shape + (3,), rgb.shape
        if mspl is not None:
            rgb[mspl(yy, xs) > 0.5] = nan_rgb
        out[r0:r1] = rgb.reshape(r1 - r0, ss, out_w, ss, 3).mean(axis=(1, 3))
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def _hash(*parts):
    h = hashlib.sha1()
    for p in parts:
        if isinstance(p, np.ndarray):
            h.update(str((p.shape, p.dtype.str)).encode())
            h.update(np.ascontiguousarray(p).tobytes())
        else:
            h.update(repr(p).encode())
    return h.hexdigest()[:16]


def banded_rgb(F, w_units, h_units, colorize, tag, grid="edges", ss=SS, nan_rgb=(0, 0, 0), k=None):
    """按当前渲染分辨率出图（带缓存）。返回 uint8 (H, W, 3)。k = 每单位像素数（不给就读 manim 的 config）。"""
    F = np.asarray(F, float)
    out_w, out_h = display_px(w_units, h_units, k)
    lo, hi = float(np.nanmin(F)), float(np.nanmax(F))
    probe = np.linspace(lo - 0.5 * (hi - lo) - 1.0, hi + 0.5 * (hi - lo) + 1.0, 4097)[None, :]
    sig = np.array(colorize(probe), dtype=float)
    key = _hash(VERSION, F, out_w, out_h, grid, ss, tuple(float(v) for v in nan_rgb), sig)
    path = os.path.join(CACHE_DIR, f"{tag}_{out_w}x{out_h}_{key}.npy")
    if os.path.exists(path):
        try:
            a = np.load(path)
            if a.shape == (out_h, out_w, 3) and a.dtype == np.uint8:
                return a
        except Exception:  # noqa: BLE001  坏文件就重算
            pass
    a = smooth_banded(F, out_w, out_h, colorize, grid=grid, ss=ss, nan_rgb=nan_rgb)
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp.npy"
    np.save(tmp, a)
    os.replace(tmp, path)
    return a


def aa_bands(s, band_rgb):
    """已经按显示像素逐点算好的场（那一期第三章 M 段 CoastMap 那种每帧现算的地形）：色带边界抗锯齿，不用超采样。
    s：连续的带坐标（像素中心上的值），第 k 带 = floor(s)；band_rgb(k) 给第 k 带的颜色（k 可以越界，由它自己截到有效范围）。
    每个像素先取本带的颜色，再按“离最近的上 / 下带边界几个像素”（局部梯度估计：距离 = 带内小数 / |∇s|）
    把跨到边界另一侧的那一部分（最多半个像素）混进相邻带的颜色。色带内部（离边界 ≥ 0.5 px）的颜色与原来逐位相同。"""
    s = np.asarray(s, float)
    gy, gx = np.gradient(s)
    g = np.hypot(gx, gy)
    k = np.floor(s)
    f = s - k
    c = np.asarray(band_rgb(k), float)
    out = c.copy()
    ml = f < 0.5 * g                      # 离下边界不到半个像素（g = 0 的平地自然不入选）
    if ml.any():
        w = (0.5 - f[ml] / g[ml])[:, None]
        out[ml] += (np.asarray(band_rgb(k[ml] - 1), float) - c[ml]) * w
    mu = (1.0 - f) < 0.5 * g              # 离上边界不到半个像素
    if mu.any():
        w = (0.5 - (1.0 - f[mu]) / g[mu])[:, None]
        out[mu] += (np.asarray(band_rgb(k[mu] + 1), float) - c[mu]) * w
    return out


def place(im, rect):
    x0, x1, y0, y1 = rect
    im.stretch_to_fit_width(x1 - x0).stretch_to_fit_height(y1 - y0).move_to([(x0 + x1) / 2, (y0 + y1) / 2, 0])
    return im


def _legacy():
    return os.environ.get("RASTER_LEGACY") == "1" or os.environ.get("ODH_RASTER_LEGACY") == "1"


def banded_image(F, rect, colorize, tag, **kw):
    """rect = (x0, x1, y0, y1)（manim 单位，图要铺满的矩形）。返回放好位置的 ImageMobject（双线性；像素数 = 显示像素数）。"""
    from manim import ImageMobject, RESAMPLING_ALGORITHMS
    x0, x1, y0, y1 = rect
    if _legacy():
        # 只给前后对比图用：原来的画法（原格点上分带、最近邻拉伸）
        F = np.asarray(F, float)
        rgb = np.array(colorize(np.where(np.isnan(F), np.nanmax(F), F)), dtype=float)
        rgb[np.isnan(F)] = np.asarray(kw.get("nan_rgb", (0, 0, 0)), float)
        im = ImageMobject(np.clip(rgb, 0, 255).astype(np.uint8))
        im.set_resampling_algorithm(RESAMPLING_ALGORITHMS["nearest"])
        return place(im, rect)
    im = ImageMobject(banded_rgb(F, x1 - x0, y1 - y0, colorize, tag, **kw))
    im.set_resampling_algorithm(RESAMPLING_ALGORITHMS["bilinear"])
    return place(im, rect)
