"""真实镜头的剖面和点列图，manim 版。

2026-12-07 作者审 P0 开场 demo 时定的（审片单 P0 第 1 轮）：
  - 剖面照 keynote-mcp 的结构图规范（..\\结构图规范.md §1、§3）：镜片 #6C6C6C 实心无描边；光线和光轴 #E6E6E6、不透明度 85%、
    1080p 下 1.6 px；胶合面白色 45%、1.3 px；光阑上下各一条白色短竖线 2 px；保护玻璃和镜片同色，右边一条像面竖线；
    非球面镜片盖一层同形的白色色块（透明度 72%）提亮。
  - 视场和光线照 lens-bench 的 Layout：三个等分视场点（最大视场角的 0 / 0.5 / 1），每个视场三条光线
    （未渐晕子午瞳区间的下沿、主光线、上沿）。画得太密（每视场十几条）作者说“太密集了”。
  - 第 2 轮（同日审 v1）：像面竖线每张剖面都要画（v1 的 S03、S08 漏了，作者说“丢失像面竖线”）。用 full()，或 glass + rays + axis + image。
  - 点列图照 E:\\Download\\Bokeh_Simulation 光斑图「对焦」那一行（session._spots 的 dots 画法）：每个波长独立随机取瞳面点，
    每个波长画成自己的颜色（_wl_color：CIE 1931 解析拟合 → sRGB），各通道取最大值叠起来；每格按光斑自己的大小定比例
    （半宽 = 最远的点 × 1.1）；+y 朝视场往外。

数据格式就是 lens-bench 内核导出的子午面几何（见 OpticalDesign_History\\animation\\p0_opening\\export_p0.js 的 geom / spotsWl）：
  geom = {elements: [{poly, front, back, cementB, asphF, asphB, cover}], rays: [{q, rays: [[[z, y], ...], ...]}],
          zImg, zStop, stopH, imgH}，单位 mm，z 向右、y 向上。
"""
import math

import numpy as np
from manim import (WHITE, Group, ImageMobject, Line, Polygon, Square, VGroup, VMobject, config,
                   RESAMPLING_ALGORITHMS)

LENS_FILL = "#6C6C6C"
RAY_COLOR = "#E6E6E6"
RAY_OPACITY = 0.85
# manim（Cairo）的 stroke_width 1 = 0.01 个画面单位，1080p 下 1 单位 = 135 px，所以 stroke_width 1 ≈ 1.35 px
RAY_W = 1.6 / 1.35                                 # 结构图规范：1.6 px
CEMENT_W, CEMENT_OPACITY = 1.3 / 1.35, 0.45
STOP_W = 2.0 / 1.35
ASPH_OPACITY = 0.28                                # 规范写“透明度 72%”
SPOT_BORDER = "#3C3C3C"                            # Bokeh 光斑格子的边框（灰 60）


def wl_color(nm):
    """波长 → 显示颜色（十六进制）。Bokeh_Simulation session._wl_color 的移植：
    436 紫蓝 / 486 青 / 546 绿 / 588 黄 / 656 红，和 Zemax 点列图的配色接近。"""
    x = float(nm)

    def g(mu, s1, s2):
        s = s1 if x < mu else s2
        return math.exp(-0.5 * ((x - mu) / s) ** 2)

    X = 1.056 * g(599.8, 37.9, 31.0) + 0.362 * g(442.0, 16.0, 26.7) - 0.065 * g(501.1, 20.4, 26.2)
    Y = 0.821 * g(568.8, 46.9, 40.5) + 0.286 * g(530.9, 16.3, 31.1)
    Z = 1.217 * g(437.0, 11.8, 36.0) + 0.681 * g(459.0, 26.0, 13.8)
    rgb = np.array([3.2406 * X - 1.5372 * Y - 0.4986 * Z, -0.9689 * X + 1.8758 * Y + 0.0415 * Z, 0.0557 * X - 0.2040 * Y + 1.0570 * Z])
    rgb = np.clip(rgb, 0.0, None)
    rgb = rgb / max(rgb.max(), 1e-9)
    if x > 560.0:
        rgb[1] = rgb[1] ** 0.37                    # 588 看着是黄色而不是橙色
    rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
    rgb = np.clip(rgb, 0, 1)
    return "#%02X%02X%02X" % tuple(int(round(v * 255)) for v in rgb)


def _rgb(hexc):
    return np.array([int(hexc[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float32) / 255.0


def densify(pts, n=160):
    """折线按长度重采样成 n 个点：Create 按段数推进，不加密的话光线在镜片里慢、出了镜片突然快（README「踩过的坑」）。"""
    p = np.asarray(pts, dtype=float)
    if len(p) < 2:
        return p
    L = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    if L[-1] <= 0:
        return p
    t = np.unique(np.concatenate([np.linspace(0, L[-1], n), L]))      # 保留原来的折点，拐角不被削圆
    return np.stack([np.interp(t, L, p[:, 0]), np.interp(t, L, p[:, 1])], 1)


def polyline(pts, color=RAY_COLOR, width=RAY_W, opacity=RAY_OPACITY, dense=False):
    m = VMobject(stroke_color=color, stroke_width=width, stroke_opacity=opacity, fill_opacity=0)
    q = densify(pts) if dense else pts
    m.set_points_as_corners([np.array([x, y, 0.0]) for x, y in q])
    return m


class Layout:
    """一只镜头的剖面。s = 画面单位 / mm；像面对齐在 x_img；光轴在 y0。"""

    def __init__(self, geom, s, x_img, y0=0.0):
        self.g, self.s, self.x_img, self.y0 = geom, s, x_img, y0
        self.x0 = x_img - geom["zImg"] * s

    def P(self, z, y):
        return (self.x0 + z * self.s, self.y0 + y * self.s)

    def x(self, z):
        return self.x0 + z * self.s

    def _poly(self, pts, **kw):
        return Polygon(*[np.array([*self.P(z, y), 0.0]) for z, y in pts], **kw)

    def glass(self):
        """所有镜片（含保护玻璃），#6C6C6C 实心无描边。"""
        return VGroup(*[self._poly(e["poly"], stroke_width=0, fill_color=LENS_FILL, fill_opacity=1) for e in self.g["elements"]])

    def cement(self):
        """胶合面：白色 45% 细线。"""
        g = VGroup()
        for e in self.g["elements"]:
            if e.get("cementB"):
                g.add(polyline([self.P(z, y) for z, y in e["back"]], WHITE, CEMENT_W, CEMENT_OPACITY))
        return g

    def rays(self, opacity=RAY_OPACITY):
        g = VGroup()
        for b in self.g["rays"]:
            for r in b["rays"]:
                g.add(polyline([self.P(z, y) for z, y in r], RAY_COLOR, RAY_W, opacity, dense=True))
        return g

    def axis(self):
        """光轴：和光线同样的实线（轴上的主光线就是光轴），从入射起点画到像面。"""
        z0 = min(p[0] for b in self.g["rays"] for r in b["rays"] for p in r[:1])
        return polyline([self.P(z0, 0), self.P(self.g["zImg"], 0)], dense=True)

    def stop(self):
        z, h = self.g["zStop"], self.g["stopH"]
        return VGroup(*[Line([*self.P(z, sg * h), 0], [*self.P(z, sg * (h * 1.4 + 0.5)), 0], color=WHITE, stroke_width=STOP_W)
                        for sg in (1, -1)])

    def image(self):
        h = self.g.get("imgH") or 21.6
        return Line([*self.P(self.g["zImg"], h), 0], [*self.P(self.g["zImg"], -h), 0], color=RAY_COLOR, stroke_width=STOP_W,
                    stroke_opacity=RAY_OPACITY)

    def asph(self):
        """非球面镜片提亮：同形白色色块，透明度 72%。"""
        return VGroup(*[self._poly(e["poly"], stroke_width=0, fill_color=WHITE, fill_opacity=ASPH_OPACITY)
                        for e in self.g["elements"] if (e.get("asphF") or e.get("asphB")) and not e.get("cover")])

    def body(self):
        """镜片 + 胶合面 + 光阑（不含光线），叠放顺序固定。"""
        return VGroup(self.glass(), self.cement(), self.stop())

    def full(self):
        """完整结构图：镜片、胶合面、光阑、光轴、光线、像面。"""
        return VGroup(self.glass(), self.cement(), self.stop(), self.axis(), self.rays(), self.image())


def spot_half(pts_by_wl, margin=1.1, floor_um=4.0):
    """Bokeh 的格子半宽：最远的点 × 1.1（µm），太小时给个下限。"""
    m = 0.0
    for arr in pts_by_wl:
        if len(arr):
            m = max(m, float(np.abs(np.asarray(arr)).max()))
    return max(m * margin, floor_um)


def spot_image(pts_by_wl, wl_nm, half_um, height, dot=None):
    """点列图栅格化：每个波长一张占位图画成自己的颜色，各通道取最大（Bokeh 的 np.maximum 叠法）。
    图的像素数和渲染分辨率一致（缩小采样会把细点吃掉）；点的大小按格子像素 / 260 取整（Bokeh 的 sc），至少 1 px。"""
    px = max(24, int(round(height / config.frame_height * config.pixel_height)))
    dot = dot or max(1, int(round(px / 260)))
    im = np.zeros((px, px, 3), np.float32)
    occ_any = np.zeros((px, px), bool)
    for arr, nm in zip(pts_by_wl, wl_nm):
        if not len(arr):
            continue
        a = np.asarray(arr, dtype=np.float64)
        c = np.floor((a[:, 0] / half_um * 0.5 + 0.5) * (px - 1) + 0.5).astype(int)
        r = np.floor((0.5 - a[:, 1] / half_um * 0.5) * (px - 1) + 0.5).astype(int)
        occ = np.zeros((px, px), bool)
        for dc in range(dot):
            for dr in range(dot):
                cc, rr = c + dc - dot // 2, r + dr - dot // 2
                ok = (cc >= 0) & (cc < px) & (rr >= 0) & (rr < px)
                occ[rr[ok], cc[ok]] = True
        im = np.maximum(im, occ[:, :, None] * _rgb(wl_color(nm))[None, None, :])
        occ_any |= occ
    rgba = np.concatenate([im, occ_any[:, :, None].astype(np.float32)], 2)
    m = ImageMobject((rgba * 255).astype(np.uint8))
    m.set_resampling_algorithm(RESAMPLING_ALGORITHMS["nearest"])
    m.height = height
    return m


def spot_tile(pts_by_wl, wl_nm, height, half_um=None):
    """一格点列图：黑底 + 灰边框 + 光斑。返回 (Group, half_um)。"""
    half = half_um or spot_half(pts_by_wl)
    box = Square(side_length=height, stroke_color=SPOT_BORDER, stroke_width=1.5, fill_color="#000000", fill_opacity=1)
    img = spot_image(pts_by_wl, wl_nm, half, height * 0.985)
    return Group(box, img), half
