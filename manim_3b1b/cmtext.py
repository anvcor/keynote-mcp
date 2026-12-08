"""不用 LaTeX 的 Computer Modern 排字：matplotlib 的 mathtext（fontset = cm）→ manim 矢量图形。

3Blue1Brown 的文字和公式是 LaTeX 默认的 Computer Modern。本机没有 LaTeX，但 matplotlib 自带同一套字体
（cmr10 / cmmi10 / cmsy10 …），mathtext 能按 TeX 的规则排公式。这里把排好的字形轮廓转成 VMobject。

    MTex(r"n_1", r"\\sin\\theta_1", "=", r"n_2", r"\\sin\\theta_2", font_size=44)   各段是独立的子组，可分别上色
    Tx("By hand, with log tables", font_size=30)                                   纯文字（Computer Modern Roman）

注意：纯文字里不要用连字符和撇号（数学模式下会变成减号和撇）。每一段都必须是能单独排版的 mathtext。
"""
import numpy as np
import matplotlib as mpl
from matplotlib.textpath import TextToPath
from matplotlib.font_manager import FontProperties
from matplotlib.path import Path
from manim import VMobject, VGroup, WHITE

mpl.rcParams['mathtext.fontset'] = 'cm'
_TTP = TextToPath()
_PROP = FontProperties(size=100)
_UNIT = 1.0e-4               # mathtext 以 100 pt 排版（1 em = 100 单位）；font_size=100 时 1 em = 1 个画面单位


def _layout(s):
    info, gmap, rects = _TTP.get_glyphs_mathtext(_PROP, "$" + s + "$")
    return info, gmap, rects


def _vmob(verts, codes, k, dx, dy, color):
    m = VMobject(stroke_width=0, fill_color=color, fill_opacity=1)

    def p(v):
        return np.array([v[0] * k + dx, v[1] * k + dy, 0.0])
    i, n = 0, len(codes)
    while i < n:
        c = codes[i]
        if c == Path.MOVETO:
            m.start_new_path(p(verts[i])); i += 1
        elif c == Path.LINETO:
            m.add_line_to(p(verts[i])); i += 1
        elif c == Path.CURVE3:
            m.add_quadratic_bezier_curve_to(p(verts[i]), p(verts[i + 1])); i += 2
        elif c == Path.CURVE4:
            m.add_cubic_bezier_curve_to(p(verts[i]), p(verts[i + 1]), p(verts[i + 2])); i += 3
        else:                                   # CLOSEPOLY
            if m.has_points():
                m.close_path()
            i += 1
    return m


def MTex(*parts, font_size=40, color=WHITE, colors=None):
    """parts 连起来整体排版；返回 VGroup，每个 part 一个子 VGroup（字形级 VMobject）。colors 可给每段单独的颜色。"""
    full = "".join(parts)
    info, gmap, rects = _layout(full)
    scale = font_size * _UNIT
    glyphs = []
    for gid, x, y, sz in info:
        verts, codes = gmap[gid]
        if len(codes) == 0:
            glyphs.append(None)
            continue
        glyphs.append(_vmob(np.asarray(verts), codes, sz * scale, x * scale, y * scale, color))
    counts = [len(_layout(part)[0]) for part in parts] if len(parts) > 1 else [len(info)]
    out = VGroup()
    if sum(counts) == len(info):
        i = 0
        for k, cnt in enumerate(counts):
            g = VGroup(*[m for m in glyphs[i:i + cnt] if m is not None])
            if colors and k < len(colors) and colors[k] is not None:
                g.set_fill(colors[k])
            out.add(g)
            i += cnt
    else:                                       # 分段数不对就不分段
        out.add(VGroup(*[m for m in glyphs if m is not None]))
    extra = VGroup(*[_vmob(np.asarray(v), c, scale, 0.0, 0.0, color) for v, c in rects])
    if len(extra):
        out.add(extra)
    return out


def _esc(s):
    return s.replace("\\", "").replace(" ", r"\ ")


def Tx(s, font_size=32, color=WHITE):
    """纯文字，Computer Modern Roman。"""
    return MTex(r"\mathrm{" + _esc(s) + "}", font_size=font_size, color=color)
