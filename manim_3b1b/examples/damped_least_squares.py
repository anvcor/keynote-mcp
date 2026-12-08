"""范例 2：阻尼最小二乘。双胶合两个变量 (c1, c2) 的评价函数地形上，不加阻尼与加阻尼各走一遍。

镜头语言：左边地形（越亮越低），中间镜头跟着当前点变形，右边两列数字逐行出现。红 = 不加阻尼，黄 = 加阻尼。
数字：地形和路径都由 doublet.py 实际算出（第一次渲染要算几十秒，结果缓存在 _landscape_*.npy）。

渲染（在 manim_3b1b 目录下）：
    fr render -ql --media_dir media examples/damped_least_squares.py DampedLeastSquares    预览 480p15
    fr parallel -qk --media_dir media examples/damped_least_squares.py DampedLeastSquares  正式 4K60（fr = fastrender，见 README「渲染」）
"""
import math
import os
import sys
import numpy as np
from manim import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from style3b1b import *
from cmtext import MTex, Tx
import doublet as DB
from optics import trace

class DampedLeastSquares(Scene):
    C1 = (-0.014, 0.036)
    C2 = (-0.057, 0.007)

    def landscape(self, nx=240, ny=260):
        cache = os.path.join(HERE, f"_landscape_{nx}x{ny}_{self.C1}_{self.C2}.npy".replace(" ", ""))
        if os.path.exists(cache):
            return np.load(cache)
        g = np.full((ny, nx), np.nan)
        for j, c2 in enumerate(np.linspace(self.C2[1], self.C2[0], ny)):
            for i, c1 in enumerate(np.linspace(self.C1[0], self.C1[1], nx)):
                m = DB.merit((c1, c2))
                if m is not None:
                    g[j, i] = math.log10(max(m, 1e-6))
        np.save(cache, g)
        return g

    def construct(self):
        X0, X1, Y0, Y1 = -6.5, -1.0, -2.85, 3.25

        def M(c1, c2):
            return np.array([X0 + (c1 - self.C1[0]) / (self.C1[1] - self.C1[0]) * (X1 - X0),
                             Y0 + (c2 - self.C2[0]) / (self.C2[1] - self.C2[0]) * (Y1 - Y0), 0.0])

        # ---- 地形：越亮越低；每 0.5 个数量级一带
        g = self.landscape()
        lo, hi = -2.5, 3.5
        t = np.clip((np.nan_to_num(g, nan=hi) - lo) / (hi - lo), 0, 1)
        t = np.floor(t * 12) / 12
        stops = np.array([[0xC7, 0xE9, 0xF1], [0x58, 0xC4, 0xDD], [0x29, 0xAB, 0xCA], [0x1C, 0x75, 0x8A], [0x0F, 0x45, 0x52], [0x07, 0x22, 0x2A]], float)
        xs = np.linspace(0, 1, len(stops))
        rgb = np.stack([np.interp(t, xs, stops[:, c]) for c in range(3)], axis=-1)
        rgb[np.isnan(g)] = [0, 0, 0]
        im = ImageMobject(rgb.astype(np.uint8))
        im.set_resampling_algorithm(RESAMPLING_ALGORITHMS["nearest"])
        im.stretch_to_fit_width(X1 - X0).stretch_to_fit_height(Y1 - Y0).move_to([(X0 + X1) / 2, (Y0 + Y1) / 2, 0])
        frame = Rectangle(width=X1 - X0, height=Y1 - Y0, stroke_color=GREY_B, stroke_width=1.5).move_to(im)
        xl = MTex(r"c_1", font_size=34).next_to(frame, DOWN, buff=0.14).align_to(frame, RIGHT)
        yl = MTex(r"c_2", font_size=34).next_to(frame, LEFT, buff=0.14).align_to(frame, UP)

        # ---- 右侧：镜头
        LS_, LX, LY = 0.14, 1.3, 0.55

        def Q(z, y):
            return np.array([LX + (z - 4.5) * LS_, LY + y * LS_, 0.0])

        def lens_mob(x):
            c1, c2 = float(x[0]), float(x[1])
            c3 = DB.solve_c3(c1, c2)
            R = [1 / c if abs(c) > 1e-9 else 0.0 for c in (c1, c2, c3)]
            e1 = glass([Q(z, y) for z, y in element_points(0.0, R[0], DB.T1, R[1], 13.5)])
            e2 = glass([Q(z, y) for z, y in element_points(DB.T1, R[1], DB.T1 + DB.T2, R[2], 13.5)])
            e2.set_fill(GLASS2_FILL, opacity=0.45)
            rays = VGroup()
            s = DB.surfs(c1, c2, 0)
            for hgt in (12.5, 6.25, -6.25, -12.5):
                trr = trace(s, -10.0, hgt, 0.0)
                pts = [Q(-9.0, hgt)]
                if trr is not None:
                    pts += [Q(h['z'], h['y']) for h in trr['hits']]
                    ze = 15.0
                    pts.append(Q(ze, trr['y'] + (ze - trr['z']) * math.tan(trr['u'])))
                else:
                    pts += [Q(0.0, hgt)] * 4
                ln = VMobject(stroke_color=YELLOW, stroke_width=2.5)
                ln.set_points_as_corners(pts)
                rays.add(ln)
            return VGroup(rays, e1, e2)

        lens_note = MTex(r"\mathrm{cemented\ doublet,}\ \ f=100\ \mathrm{mm},\ \ f/4", font_size=22, color=GREY_B).move_to([LX, LY - 13.5 * LS_ - 0.5, 0])
        c1_lab = MTex(r"c_1", font_size=28).move_to(Q(-3.0, 16.5))
        c2_lab = MTex(r"c_2", font_size=28).move_to(Q(8.5, 16.5))
        c1_tick = Line(Q(-1.8, 15.6), Q(0.2, 13.9), color=GREY_B, stroke_width=1.5)
        c2_tick = Line(Q(7.6, 15.6), Q(6.2, 13.9), color=GREY_B, stroke_width=1.5)

        # ---- 右侧：评价函数数列
        colx = [3.7, 5.35]
        phi_lab = MTex(r"\mathrm{merit\ function}\ \ \varphi", font_size=26, color=GREY_B).move_to([colx[0], 3.2, 0], aligned_edge=LEFT)
        hdr = VGroup(Tx("undamped", 28, RED).move_to([colx[0], 2.7, 0], aligned_edge=LEFT),
                     Tx("damped", 28, YELLOW).move_to([colx[1], 2.7, 0], aligned_edge=LEFT))

        def fmt(m):
            return f"{float(f'{m:.2g}'):g}"

        def entry(col, row, m, color=WHITE):
            e = Tx("ray fails", 28, color) if m is None else MTex(fmt(m), font_size=32, color=color)
            return e.move_to([colx[col], 2.15 - 0.47 * row, 0], aligned_edge=LEFT)

        xA, xB = (0.016, -0.020), (0.016, 0.002)
        lsA, dlsA = DB.run_ls(xA, 5), DB.run_dls(xA, 5)
        lsB, dlsB = DB.run_ls(xB, 3), DB.run_dls(xB, 11)

        self.play(FadeIn(im), Create(frame), FadeIn(xl), FadeIn(yl), run_time=1.4)
        lens = lens_mob(xA)
        start = Dot(M(*xA), radius=0.09, color=WHITE)
        self.play(FadeIn(start, scale=2.5), FadeIn(lens), FadeIn(lens_note),
                  FadeIn(c1_lab), FadeIn(c2_lab), Create(c1_tick), Create(c2_tick), run_time=1.0)
        self.wait(1.6)
        self.play(FadeIn(phi_lab), FadeIn(hdr), run_time=0.6)

        def walk(path, col, color, rt, cur):
            lines, nums = VGroup(), VGroup()
            first = entry(col, 0, path[0][1])
            self.play(FadeIn(first), run_time=0.3)
            nums.add(first)
            for k in range(1, len(path)):
                p0, p1, m = path[k - 1][0], path[k][0], path[k][1]
                ln = Line(M(*p0), M(*p1), color=color, stroke_width=4)
                d = Dot(M(*p1), radius=0.055, color=color)
                bad = m is None or m > path[k - 1][1]
                e = entry(col, k, m, RED if bad else WHITE)
                anims = [Create(ln), FadeIn(e, shift=UP * 0.1)]
                if m is not None:
                    anims.append(Transform(cur, lens_mob(p1)))
                self.play(*anims, run_time=rt)
                self.add(d)
                lines.add(ln, d)
                nums.add(e)
                if bad and m is not None:
                    self.play(Indicate(e, color=RED, scale_factor=1.3), run_time=0.7)
            return lines, nums, cur

        # ---- 起点 A
        lA, nA, lens = walk(lsA, 0, RED, 0.9, lens)
        self.wait(1.8)
        self.play(Transform(lens, lens_mob(xA)), run_time=0.5)
        lD, nD, lens = walk([(a, m) for a, m, _ in dlsA], 1, YELLOW, 0.8, lens)
        self.wait(1.4)
        vA = Dot(M(*dlsA[-1][0]), radius=0.07, color=WHITE)
        vB = Dot(M(*lsA[-1][0]), radius=0.07, color=WHITE)
        labA = MTex(fmt(dlsA[-1][1]), font_size=26).next_to(vA, RIGHT, buff=0.12)
        labB = MTex(fmt(lsA[-1][1]), font_size=26).next_to(vB, LEFT, buff=0.12)
        self.play(FadeIn(vA, scale=2), FadeIn(vB, scale=2), FadeIn(labA), FadeIn(labB), run_time=0.7)
        self.wait(2.0)

        # ---- 起点 B
        self.play(FadeOut(lA), FadeOut(lD), FadeOut(nA), FadeOut(nD), FadeOut(start), run_time=0.6)
        startB = Dot(M(*xB), radius=0.09, color=WHITE)
        self.play(FadeIn(startB, scale=2.5), Transform(lens, lens_mob(xB)), run_time=0.8)
        self.wait(0.6)
        p1 = lsB[1][0]
        dvec = M(*p1) - M(*xB)
        dvec = dvec / np.linalg.norm(dvec)
        tmax = min((X1 - M(*xB)[0]) / dvec[0] if dvec[0] > 0 else 99, (Y1 - M(*xB)[1]) / dvec[1] if dvec[1] > 0 else 99)
        out = Arrow(M(*xB), M(*xB) + dvec * tmax, color=RED, stroke_width=4, buff=0, max_tip_length_to_length_ratio=0.1)
        e0, e1 = entry(0, 0, lsB[0][1]), entry(0, 1, None, RED)
        self.play(FadeIn(e0), run_time=0.3)
        self.play(GrowArrow(out), FadeIn(e1, shift=UP * 0.1), run_time=0.9)
        self.wait(1.6)
        lDB, nDB, lens = walk([(a, m) for a, m, _ in dlsB], 1, YELLOW, 0.42, lens)
        self.wait(1.0)
        two = Tx("two local minima", 30).move_to(M(-0.001, -0.004))
        arA = Arrow(two.get_bottom() + RIGHT * 0.6, vA.get_center() + UP * 0.12 + LEFT * 0.05, color=WHITE, stroke_width=2.5, buff=0.1, max_tip_length_to_length_ratio=0.12)
        arB = Arrow(two.get_bottom() + LEFT * 0.3, vB.get_center() + UP * 0.14, color=WHITE, stroke_width=2.5, buff=0.1, max_tip_length_to_length_ratio=0.08)
        self.play(Write(two), GrowArrow(arA), GrowArrow(arB), run_time=1.2)
        self.play(Indicate(vA, color=WHITE, scale_factor=2.0), Indicate(vB, color=WHITE, scale_factor=2.0), run_time=1.0)
        self.wait(3.0)
