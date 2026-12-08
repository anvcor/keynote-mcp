"""3b1b 流派的公共样式：底色、颜色分工、画面边距、镜头（推近 / 跟随 / 拉远）和镜片画法。

用法（场景文件开头）：
    from manim import *
    from style3b1b import *
    from cmtext import MTex, Tx

颜色只用 manim 自带的 3b1b 调色板，下面的名字说明每种颜色派什么用场。
"""
import math
import os
import numpy as np

# LaTeX（TinyTeX，2026-12-08 装在 E:\TinyTeX）。已加进用户 PATH，但装之前就开着的进程看不到，
# 这里补一次，MathTex / Tex / DecimalNumber 就能用。
_TEX_BIN = r"E:\TinyTeX\bin\windows"
if os.path.isdir(_TEX_BIN) and _TEX_BIN.lower() not in os.environ.get("PATH", "").lower():
    os.environ["PATH"] = _TEX_BIN + os.pathsep + os.environ.get("PATH", "")

from manim import (config, Polygon, Rectangle, BLACK, BLUE, BLUE_B, BLUE_D, GREEN, GREY, GREY_B, GREY_D,
                   RED, TEAL_E, WHITE, YELLOW)

config.background_color = "#000000"

# ---- 颜色分工
GLASS_FILL, GLASS_EDGE = BLUE_D, BLUE_B      # 镜片：深蓝填充（35%）+ 浅蓝细边
GLASS2_FILL = TEAL_E                         # 需要区分两种玻璃时的第二种
RAY = YELLOW                                 # 光线；也用来标“好的那条路”和要强调的数字
ANGLE_IN, ANGLE_OUT = BLUE, GREEN            # 成对的两个量（入射角 / 折射角）；公式里的符号跟着同色
BAD = RED                                    # 变坏的结果、失败的路径
LABEL = GREY_B                               # 次要的短标签
SOURCE = GREY                                # 出处小字
AXIS = GREY_D                                # 光轴、坐标轴

# ---- 画面：14.222 × 8 个单位，1080p 时 1 个单位 = 135 像素
FRAME_RIGHT = 7.11
# 字幕另做 SRT、不烧进画面（作者 2026-12-07：“底部就不用留空白给字幕了，整个画面都可以参与构图”），
# 底边只留和左右上一样的小边距。旧值是 -4 + 80/135 + 0.05（y = 1000 像素以下留给字幕）。
SAFE_BOTTOM = -4 + 0.2


def sag(R, y):
    """球面矢高。R = 0 当平面由调用者处理。"""
    if abs(y) >= abs(R):
        y = math.copysign(abs(R) * 0.999, y)
    return R - math.copysign(math.sqrt(R * R - y * y), R)


def element_points(zf, Rf, zb, Rb, h, n=28):
    """一片镜片的轮廓点 (z, y)：前表面自下而上，后表面自上而下。Rf / Rb = 0 表示平面。"""
    ys = np.linspace(-h, h, n)
    front = [(zf + (sag(Rf, y) if Rf else 0.0), y) for y in ys]
    back = [(zb + (sag(Rb, y) if Rb else 0.0), y) for y in ys[::-1]]
    return front + back


def wrap(a):
    """角度折回 (-π, π]。"""
    return (a + math.pi) % (2 * math.pi) - math.pi


class World:
    """物理坐标 (z, y) → 画面坐标，并记录整体缩放和平移。

    3b1b 式的镜头不是真的动摄像机，而是把所有“世界里的东西”放进一个 VGroup 一起缩放、平移：
        self.play(world.animate.scale(k, about_point=p).shift(d))
        W.zoom(k, p); W.shift(d)          # 同步记账，之后 W.P(z, y) 仍然指向正确的位置
    """

    def __init__(self, S, ox, oy):
        self.S, self.o = S, np.array([ox, oy, 0.0])

    def P(self, z, y):
        return np.array([z * self.S, y * self.S, 0.0]) + self.o

    def zoom(self, k, about):
        self.o = about + k * (self.o - about)
        self.S *= k

    def shift(self, d):
        self.o = self.o + d


def glass(points, fill=GLASS_FILL, opacity=0.35):
    """镜片：points 是画面坐标的轮廓点。"""
    return Polygon(*points, stroke_color=GLASS_EDGE, stroke_width=2, fill_color=fill, fill_opacity=opacity)


def text_mask(x_left):
    """右侧文字区的黑色遮片。推近以后光轴和镜片会伸进文字区，先垫这一块再放文字。"""
    m = Rectangle(width=7.2 - x_left, height=8.2, stroke_width=0, fill_color=BLACK, fill_opacity=1)
    m.move_to([(7.2 + x_left) / 2, 0, 0])
    return m
