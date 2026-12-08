"""范例 1：追一条光线。一条光线逐面穿过 Cooke 三片式，每个面一次折射，右侧累计手算和 FUJIC 的耗时。

镜头语言：全景 → 推近到第 1 面 → 逐面跟随 → 拉远到像面。公式里的 θ1、θ2 与图上的两个角同色。
数字：角度和折射率是 optics.py 实际追迹的结果；每面耗时取自岡崎文次 1974 表 3（斜光線：手算约 4 分，FUJIC 约 0.25 秒）。

渲染（在 manim_3b1b 目录下）：
    fr render -ql --media_dir media examples/trace_one_ray.py TraceOneRay        预览 480p15
    fr parallel -qk --media_dir media examples/trace_one_ray.py TraceOneRay      正式 4K60（fr = fastrender，见 README「渲染」）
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
from optics import COOKE, cooke_surfs, trace

class TraceOneRay(Scene):
    def construct(self):
        SW, SZ = 0.165, 0.27
        W = World(SW, -24.0 * SW, 0.7)
        surfs = cooke_surfs()
        u0, zs = math.radians(14), -14.0

        def stop_h(y0):
            return trace(surfs, zs, y0, u0)['hits'][COOKE['stop']]['y'] - 3.0
        a, b = -6.0, -4.0
        for _ in range(40):
            fa, fb = stop_h(a), stop_h(b)
            if abs(fb - fa) < 1e-14:
                break
            a, b = b, b - fb * (b - a) / (fb - fa)
        y0 = b
        tr = trace(surfs, zs, y0, u0)
        hits = tr['hits']
        zi = COOKE['image_z']
        yi = tr['y'] + (zi - tr['z']) * math.tan(tr['u'])

        # ---- 全景
        axis = Line(W.P(-16, 0), W.P(64, 0), color=GREY_D, stroke_width=1.5)
        els = VGroup(*[glass([W.P(z, y) for z, y in element_points(COOKE['z'][k], COOKE['R'][k], COOKE['z'][k + 1], COOKE['R'][k + 1], COOKE['semi'][k])])
                       for k in (0, 2, 4)])
        imgpl = Line(W.P(zi, -15), W.P(zi, 15), color=GREY_B, stroke_width=2)
        world = VGroup(axis, els, imgpl)
        self.play(Create(axis), LaggedStart(*[DrawBorderThenFill(e) for e in els], lag_ratio=0.25), run_time=1.8)
        self.play(Create(imgpl), run_time=0.5)

        def ray(p0, p1):
            return Line(p0, p1, color=YELLOW, stroke_width=4)
        seg = ray(W.P(zs, y0), W.P(hits[0]['z'], hits[0]['y']))
        self.play(Create(seg), run_time=1.2, rate_func=linear)
        world.add(seg)

        # ---- 推近到第 1 面
        A = np.array([-4.5, 0.45, 0.0])
        hp = W.P(hits[0]['z'], hits[0]['y'])
        k = SZ / SW
        self.play(world.animate.scale(k, about_point=hp).shift(A - hp), run_time=1.5)
        W.zoom(k, hp)
        W.shift(A - hp)

        # ---- HUD（右侧文字区先铺一块黑色遮片，盖住伸过来的光轴和镜片）
        HX = 1.45
        mask = text_mask(HX - 0.35)
        self.play(FadeIn(mask), run_time=0.3)
        eq = MTex(r"n_1", r"\,\sin\theta_1", r"=", r"n_2", r"\,\sin\theta_2", font_size=52, colors=[None, BLUE, None, None, GREEN])
        eq.move_to([HX, 2.75, 0], aligned_edge=LEFT)

        def numbers(h):
            m = MTex(f"{h['n1']:.3f}", r"\times", rf"\sin {abs(math.degrees(h['i'])):.2f}^\circ", "=",
                     f"{h['n2']:.3f}", r"\times", rf"\sin {abs(math.degrees(h['r'])):.2f}^\circ",
                     font_size=30, colors=[None, None, BLUE, None, None, None, GREEN])
            m.move_to([HX, 1.85, 0], aligned_edge=LEFT)
            return m

        def clocks(n, at=None, hi=False):
            hand = MTex(rf"{4 * n}\ \mathrm{{min}}", font_size=54, color=YELLOW if hi else WHITE)
            fuj = MTex(rf"{0.25 * n:g}\ \mathrm{{s}}", font_size=54)
            g = VGroup(
                VGroup(Tx("by hand, with log tables", 26, GREY_B), hand).arrange(DOWN, buff=0.22, aligned_edge=LEFT),
                VGroup(Tx("FUJIC, 1956", 26, GREY_B), fuj).arrange(DOWN, buff=0.22, aligned_edge=LEFT),
            ).arrange(RIGHT, buff=0.9, aligned_edge=UP)
            if at is None:
                g.move_to([HX, -1.35, 0], aligned_edge=LEFT)
            else:
                g.move_to(at)
            return g
        count_lab = lambda n: Tx(f"surface {n} of 6", 26, GREY_B).move_to([HX, -0.25, 0], aligned_edge=LEFT)
        src = Tx("time per surface: Okazaki (1974), Table 3", 22, GREY).move_to([HX, -2.75, 0], aligned_edge=LEFT)

        cur_num = cur_clock = cur_count = None
        stub = None
        for k, h in enumerate(hits):
            nz, ny = h['normal']
            nv = np.array([nz, ny, 0.0])
            a_n = math.atan2(ny, nz)
            a_in = math.atan2(-h['d_in'][1], -h['d_in'][0])
            a_out = math.atan2(h['d_out'][1], h['d_out'][0])
            d_in_ang, d_out_ang = wrap(a_in - a_n), wrap(a_out - a_n - math.pi)
            normal = DashedLine(A + nv * 2.0, A - nv * 2.0, color=WHITE, stroke_width=1.5, dash_length=0.09)
            arc1 = Arc(radius=1.05, start_angle=a_n, angle=d_in_ang, arc_center=A, color=BLUE, stroke_width=4)
            arc2 = Arc(radius=1.25, start_angle=a_n + math.pi, angle=d_out_ang, arc_center=A, color=GREEN, stroke_width=4)
            m1 = a_n + d_in_ang / 2
            m2 = a_n + math.pi + d_out_ang / 2
            def lab_at(base, d, r):                 # 角小（< 13°）时夹缝放不下字：标注放到光线外侧
                if abs(d) < 0.23:
                    ang, rr = base + d + math.copysign(0.24, d if d else 1.0), r + 0.1
                else:
                    ang, rr = base + d / 2, r + 0.4
                return A + rr * np.array([math.cos(ang), math.sin(ang), 0])
            lab1 = MTex(r"\theta_1", font_size=30, color=BLUE).move_to(lab_at(a_n, d_in_ang, 1.05))
            lab2 = MTex(r"\theta_2", font_size=30, color=GREEN).move_to(lab_at(a_n + math.pi, d_out_ang, 1.25))
            dot = Dot(A, radius=0.05, color=WHITE)
            marks = VGroup(normal, arc1, arc2, lab1, lab2, dot)

            if k < len(hits) - 1:
                nxt = ray(A, W.P(hits[k + 1]['z'], hits[k + 1]['y']))
            else:
                nxt = ray(A, A + 3.2 * np.array([h['d_out'][0], h['d_out'][1], 0.0]))
                stub = nxt
            new_num, new_clock, new_count = numbers(h), clocks(k + 1), count_lab(k + 1)

            if k == 0:
                self.play(Create(normal), FadeIn(dot), run_time=0.7)
                self.play(Create(arc1), FadeIn(lab1), run_time=0.6)
                self.play(Create(nxt), run_time=0.8, rate_func=linear)
                self.play(Create(arc2), FadeIn(lab2), run_time=0.6)
                self.play(Write(eq), run_time=1.3)
                self.play(FadeIn(new_num, shift=UP * 0.15), run_time=0.6)
                self.wait(1.2)
                self.play(FadeIn(new_count), FadeIn(new_clock, shift=UP * 0.15), FadeIn(src), run_time=0.8)
                self.wait(1.4)
            else:
                self.play(FadeIn(normal), FadeIn(dot), Create(arc1), FadeIn(lab1), run_time=0.35)
                self.play(Create(nxt), Create(arc2), FadeIn(lab2),
                          FadeOut(cur_num, shift=UP * 0.15), FadeIn(new_num, shift=UP * 0.15),
                          FadeOut(cur_clock), FadeIn(new_clock), FadeOut(cur_count), FadeIn(new_count),
                          run_time=0.5, rate_func=linear)
                self.wait(0.55)
            world.add(nxt)
            cur_num, cur_clock, cur_count = new_num, new_clock, new_count
            if k < len(hits) - 1:
                nh = W.P(hits[k + 1]['z'], hits[k + 1]['y'])
                self.play(FadeOut(marks), world.animate.shift(A - nh), run_time=0.55)
                W.shift(A - nh)
            else:
                self.wait(0.5)
                self.play(FadeOut(marks), FadeOut(eq), FadeOut(cur_num), FadeOut(cur_count), FadeOut(src), FadeOut(mask), run_time=0.5)

        # ---- 拉远：整条光线落到像面
        world.remove(stub)
        self.remove(stub)
        target = World(SW, -24.0 * SW, 0.7)
        kk = SW / W.S
        about = W.P(0, 0)
        dest = target.P(0, 0)
        end_clock = clocks(6, at=[0, -1.9, 0])
        self.play(world.animate.scale(kk, about_point=about).shift(dest - about),
                  Transform(cur_clock, end_clock), run_time=1.6)
        last = ray(target.P(tr['z'], tr['y']), target.P(zi, yi))
        self.play(Create(last), run_time=1.0, rate_func=linear)
        self.play(FadeIn(Dot(target.P(zi, yi), radius=0.07, color=YELLOW), scale=2.5), run_time=0.4)
        final = clocks(6, at=[0, -1.9, 0], hi=True)
        self.play(Transform(cur_clock[0][1], final[0][1]), run_time=0.6)
        self.play(Indicate(cur_clock[0][1], color=YELLOW, scale_factor=1.15), run_time=0.9)
        self.wait(2.5)
