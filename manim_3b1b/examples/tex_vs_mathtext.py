"""LaTeX（MathTex / DecimalNumber）与 cmtext.MTex 的对照（2026-12-08）。在 examples 目录：
    E:\Download\manim\.venv\Scripts\manim.exe -qh -s --media_dir ..\media tex_vs_mathtext.py TexCheck
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from style3b1b import *          # 导入时把 TinyTeX 补进 PATH
from manim import *
from cmtext import MTex, Tx

config.background_color = BLACK


class TexCheck(Scene):
    def construct(self):
        a = Tx("matplotlib mathtext (cmtext.MTex)", 26, GREY_B).to_edge(UP, buff=0.5).shift(LEFT * 3.3)
        b = Text("LaTeX (MathTex / DecimalNumber)", font_size=22, color=GREY_B).to_edge(UP, buff=0.55).shift(RIGHT * 3.3)
        rows = [
            (r"f' = 75.00\,\mathrm{mm}", r"f' = 75.00\,\mathrm{mm}"),
            (r"\Delta l' = {-0.485}\,\mathrm{mm}", r"\Delta l' = -0.485\,\mathrm{mm}"),
            (r"\mathrm{MTF}_{30} = 0.62", r"\mathrm{MTF}_{30} = 0.62"),
            (r"x = \frac{-b \pm \sqrt{b^2-4ac}}{2a}", r"x = \frac{-b \pm \sqrt{b^2-4ac}}{2a}"),
            (r"0123456789", r"0123456789"),
        ]
        y = 2.2
        for l, r in rows:
            left = MTex(l, font_size=40).move_to([-3.3, y, 0])
            right = MathTex(r, font_size=40).move_to([3.3, y, 0])
            self.add(left, right)
            y -= 1.0
        dn = DecimalNumber(-0.4853, num_decimal_places=4, include_sign=True, font_size=40).move_to([3.3, y, 0])
        self.add(a, b, dn, Line([0, 3.3, 0], [0, -3.3, 0], color=GREY_D, stroke_width=1))
