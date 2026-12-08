"""镜号写法的最小范例：三个镜头，对应分镜表的 S01–S03（见 templates/分镜表.md 里的示例行）。

S01 全景：一块玻璃，一条光线射向表面。
S02 光线折进玻璃，入射角（蓝）、折射角（绿）出现，同色的一般式。
S03 代入实际数，下面一行是算出来的结果。

数字：n1 = 1.000，n2 = 1.620，θ1 = 30°，θ2 由折射定律算出（17.98°），不是手填的。

渲染（在 manim_3b1b 目录下）：
    fr render -ql --save_sections --media_dir media examples/shots_demo.py ShotsDemo    （fr = fastrender，见 README「渲染」）
    python shots.py sheet media/videos/shots_demo/480p15/sections check.jpg
有配音时：把 S01.mp3… 放进一个目录，python shots.py timing <目录> timing.json，再渲染，每个镜头会补足到配音时长。
"""
import math
import os
import sys
from manim import *

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from style3b1b import *
from cmtext import MTex, Tx
from shots import Shots

N1, N2, TH1 = 1.000, 1.620, 30.0
TH2 = math.degrees(math.asin(N1 * math.sin(math.radians(TH1)) / N2))


class ShotsDemo(Scene):
    def construct(self):
        S = Shots(self)
        hit = np.array([-2.2, 0.0, 0.0])
        d_in = np.array([math.sin(math.radians(TH1)), -math.cos(math.radians(TH1)), 0.0])
        d_out = np.array([math.sin(math.radians(TH2)), -math.cos(math.radians(TH2)), 0.0])

        # ---- S01 全景
        S.start("S01")
        block = Rectangle(width=6.0, height=3.2, stroke_color=GLASS_EDGE, stroke_width=2,
                          fill_color=GLASS_FILL, fill_opacity=0.35).move_to(hit + np.array([0, -1.6, 0]))
        normal = DashedLine(hit + UP * 2.4, hit + DOWN * 2.4, color=AXIS, stroke_width=2)
        ray_in = Line(hit - 3.2 * d_in, hit, color=RAY, stroke_width=4)
        self.play(DrawBorderThenFill(block), run_time=1.2)
        self.play(Create(ray_in), run_time=1.0, rate_func=linear)

        # ---- S02 折射，角和一般式同色
        S.start("S02")
        ray_out = Line(hit, hit + 2.9 * d_out, color=RAY, stroke_width=4)
        self.play(Create(normal), run_time=0.6)
        self.play(Create(ray_out), run_time=1.0, rate_func=linear)
        a1 = Arc(radius=0.9, start_angle=PI / 2, angle=math.radians(TH1), arc_center=hit, color=ANGLE_IN, stroke_width=4)
        a2 = Arc(radius=0.9, start_angle=-PI / 2, angle=math.radians(TH2), arc_center=hit, color=ANGLE_OUT, stroke_width=4)
        # 标注放在弧的同一侧：θ1 在法线和入射光之间（左上），θ2 放到折射光外侧（右下），不压在光线上
        def at(deg_from_up, r):
            a = math.radians(deg_from_up)
            return hit + r * np.array([math.sin(a), math.cos(a), 0.0])
        l1 = MTex(r"\theta_1", font_size=40, color=ANGLE_IN).move_to(at(-11, 1.5))
        l2 = MTex(r"\theta_2", font_size=40, color=ANGLE_OUT).move_to(at(180 - TH2 - 16, 1.25))
        self.play(Create(a1), Write(l1), run_time=0.8)
        self.play(Create(a2), Write(l2), run_time=0.8)
        eq = MTex(r"n_1", r"\,\sin\theta_1", "=", r"n_2", r"\,\sin\theta_2", font_size=52,
                  colors=[None, ANGLE_IN, None, None, ANGLE_OUT]).move_to([3.6, 2.2, 0])
        self.play(Write(eq), run_time=1.2)

        # ---- S03 代入数，下面是算出来的结果
        S.start("S03")
        num = MTex(f"{N1:.3f}", rf"\times\sin {TH1:.2f}^\circ", "=", f"{N2:.3f}", rf"\times\sin {TH2:.2f}^\circ",
                   font_size=30, colors=[None, ANGLE_IN, None, None, ANGLE_OUT])
        num.next_to(eq, DOWN, buff=0.5).align_to(eq, LEFT)
        note = Tx("computed", 24, LABEL).next_to(num, DOWN, buff=0.3).align_to(num, LEFT)
        self.play(TransformFromCopy(eq, num), run_time=1.2)
        self.play(FadeIn(note), run_time=0.5)
        self.wait(0.5)
        S.finish()
