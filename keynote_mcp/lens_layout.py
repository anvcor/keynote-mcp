"""Lens layout drawings from CODE V (Windows): .len -> VIE (3 fields, real vignetted rays) -> DXF -> clean vector art.

One CODE V engine is started per call and used for every lens in it (start-up is ~10 s, each lens < 1 s).
Outputs per lens, in the same style as the Meike 85 MIX II structure page (#6C6C6C fill on #2C2C2C, thin light rays):
  <stem>_layout.svg            editable vector art, one path per element / ray (ids E01_FCD1, ray_F2_mid_1 ...)
  <stem>_layout_labeled.svg    + glass names with bent arrows (optional)
  <stem>_layout_mm.dxf         1:1 mm CAD drawing, layers LENS / CEMENT / RAYS_* / STOP / IMAGE_PLANE / AXIS / GLASS_TEXT
  <stem>_CODEV_<zoom>.dxf      the raw CODE V export (plot inches)
  .png / .pdf                  optional, need PyMuPDF (labels need matplotlib + Arial to become outlines)
Only the standard library is needed for SVG and DXF.
"""
import math
import os
import re
import shutil
import tempfile
import time

IN_MM = 25.4

try:  # pywin32 is only needed for the CODE V COM call
    import pythoncom
    import win32com.client
except Exception:  # pragma: no cover
    pythoncom = None
    win32com = None


class LayoutError(RuntimeError):
    pass


# ------------------------------------------------------------------ CODE V ---

def _com_engines():
    """PIDs of COM-launched CODE V engines (codevm.exe ... -com). The user's own GUI engine has no -com flag. Needs psutil."""
    try:
        import psutil
    except ImportError:
        return None
    out = {}
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if (p.info["name"] or "").lower() == "codevm.exe" and " -com " in " ".join(p.info["cmdline"] or []) + " ":
                out[p.pid] = p
        except Exception:
            pass
    return out


class CodeV:
    """Short-lived CODE V COM engine working in an ASCII scratch folder (CODE V dislikes non-ASCII paths).
    StopCodeV() often leaves the codevm.exe engine running, so engines that appeared during this session are ended too."""

    def __init__(self):
        if win32com is None:
            raise LayoutError("缺少 pywin32：请运行 python -m pip install pywin32")
        base = tempfile.gettempdir()
        try:
            base.encode("ascii")
        except UnicodeEncodeError:
            base = r"C:\Users\Public"
        self.dir = tempfile.mkdtemp(prefix="kmcv_", dir=base)
        self.before = _com_engines()
        try:
            self.cv = win32com.client.Dispatch("CodeV.Command")
        except Exception as e:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise LayoutError("启动不了 CODE V（COM 对象 CodeV.Command）：%s" % e)
        self.cv.SetStartingDirectory(self.dir)
        self.cv.StartCodeV()

    def cmd(self, text, check=True):
        r = str(self.cv.Command(text))
        if check and re.search(r"^\s*Error:", r, re.M):
            raise LayoutError("CODE V 命令失败：%s\n%s" % (text, r.strip()[:400]))
        return r

    def close(self):
        try:
            self.cv.StopCodeV()
        except Exception:
            pass
        self.cv = None
        after = _com_engines()
        if self.before is not None and after is not None:
            for pid, p in after.items():
                if pid not in self.before:
                    try:
                        p.terminate()
                    except Exception:
                        pass
        time.sleep(0.2)
        shutil.rmtree(self.dir, ignore_errors=True)


def _spec_numbers(lis, key):
    """numbers of a SPECIFICATION DATA row (e.g. YRI) that may continue on following lines"""
    vals, on = [], False
    for ln in lis.splitlines():
        t = ln.split()
        if not t:
            on = False
            continue
        if t[0] == key:
            on, t = True, t[1:]
        elif on and not re.match(r"^[-+0-9.]", t[0]):
            on = False
        if on:
            for x in t:
                try:
                    vals.append(float(x))
                except ValueError:
                    on = False
                    break
    return vals


def pick_fields(lis, fields=None):
    """-> (list of field numbers (1-based), heights or None). Default: on-axis, the field nearest 55 % of the maximum, the last."""
    heights = None
    for key in ("YRI", "YAN", "YOB", "YIM"):
        v = _spec_numbers(lis, key)
        n = len(_spec_numbers(lis, "XRI")) or len(v)
        if v and len(v) >= n >= 1:
            heights = [abs(x) for x in v[:n]]
            break
    n = len(heights) if heights else len(_spec_numbers(lis, "XRI"))
    if fields:
        sel = sorted(set(int(k) for k in fields))
    elif heights and n >= 3:
        top = max(heights)
        mid = min(range(1, n - 1), key=lambda i: abs(heights[i] - 0.55 * top))
        sel = sorted({1, mid + 1, n})
    elif n:
        sel = sorted({1, (n + 1) // 2, n})
    else:
        sel = [1]
    if len(sel) > 3:
        raise LayoutError("最多 3 个视场（给了 %s）" % sel)
    if n and any(k < 1 or k > n for k in sel):
        raise LayoutError("视场号超出范围 1..%d：%s" % (n, sel))
    return sel, n, heights


def glass_surfaces(lis):
    """[(surface, glass)] for every surface that starts a glass element, in order (from the LIS dump)"""
    out = []
    for ln in lis.splitlines():
        m = re.match(r"^\s*(\d+):\s+(\S+)\s+(\S+)\s+(\S+)", ln)
        if not m:
            continue
        g = m.group(4)
        if re.fullmatch(r"[+-]?\d+(\.\d*)?([eE][+-]?\d+)?", g) and not re.fullmatch(r"\d{6}", g):
            continue            # a number: CCY column, no glass on this surface
        if g in ("PIK", "OAL", "REFL", "TIR", "AIR"):
            continue
        out.append((int(m.group(1)), g))
    return out


def _semi_apertures(eng):
    """[MAP of S1 .. Sn] in mm: CODE V's clear semi-aperture of every surface (user CIR, else the default aperture from the
    reference rays), the largest over all zoom / focus positions. [] if the engine does not answer."""
    def val(expr):
        m = re.search(r"=\s*([-+]?\d+\.?\d*(?:[eE][-+]?\d+)?)", eng.cmd("EVA " + expr, check=False))
        return float(m.group(1)) if m else 0.0
    try:
        return [val("(MAP S%d)" % s) for s in range(1, int(val("(NUM S)")) + 1)]
    except Exception:
        return []


FLAT_MARGIN_MM = 1.0      # flat-rim drawings: every surface drawn this far beyond its clear aperture (author 2026-12-05:
#                           「能不能在lens-bench风格的Layout基础上再延伸1mm？」)
NEGATIVE_SMALL_SURFACE = "step"   # "step": a negative element's small surface ends like every other one (MAP + margin, radial
#                                   step); "curve": it follows its curve outward (_codev_style_surfaces). "curve" made a spike on
#                                   25 MIX L1 (author: 「不行啊，直接变成尖刺了」), so it is off until he picks a look.


def _plate_surfaces(lis):
    """surfaces of flat-flat glass elements (cover glass, filters): both radii INFINITY in the LIS dump"""
    rdy = {}
    for ln in lis.splitlines():
        m = re.match(r"^\s*(\d+):\s+(\S+)\s", ln)
        if m:
            rdy[int(m.group(1))] = m.group(2).upper()
    out = set()
    for s, _g in glass_surfaces(lis):
        if rdy.get(s, "").startswith("INF") and rdy.get(s + 1, "").startswith("INF"):
            out |= {s, s + 1}
    return out


def _codev_style_surfaces(g, sd_mm):
    """[(surface, semi-aperture mm)] that the flat-rim drawing continues along their curve, CODE V style (author 2026-12-05:
    「负镜的小口径那一个表面可以参考code v的风格」): for every negative element (edge thicker than the centre, measured at the
    smaller of its two clear apertures on the plain VIE profiles) the surface with the smaller clear aperture, when it faces
    air, is drawn out to the element's outer radius instead of ending in a radial step. A concave surface only gets further
    from the other surface as it goes out, so no knife edge appears; positive elements keep the flat step."""
    k, ya = g["scale"] / IN_MM, g["axis_y"]
    out = []
    for i, (f, b) in enumerate(g["elems"]):
        if g["plate"][i]:
            continue
        s = g["surf"][i]
        if not (0 < s < len(sd_mm)) or min(sd_mm[s - 1], sd_mm[s]) <= 0:
            continue
        m_f, m_b = sd_mm[s - 1], sd_mm[s]
        h = min(m_f, m_b) * k
        xf0, xb0, xf1, xb1 = _x_at(f, ya), _x_at(b, ya), _x_at(f, ya + h), _x_at(b, ya + h)
        if None in (xf0, xb0, xf1, xb1) or (xb1 - xf1) <= (xb0 - xf0):
            continue                                              # positive (or plano) element: keep the flat step
        front_air = not (i > 0 and g["cem"][i - 1])
        back_air = not (i < len(g["cem"]) and g["cem"][i])
        small = s if m_f < m_b else s + 1
        if (small == s and front_air) or (small == s + 1 and back_air):
            out.append((small, max(m_f, m_b)))
    return out


def _vie_dxf(eng, tag, sel, n, ray_ext, zoom, path):
    eng.cmd("GRA %s" % tag)
    eng.cmd("VIE")
    eng.cmd("ERI %g" % -abs(ray_ext))
    for k in range(1, n + 1):
        if k not in sel:
            eng.cmd("FLD F%d N" % k)
    for k, col in zip(sel, ("RED", "GRE", "BLU")):
        eng.cmd("FLD F%d %s" % (k, col))
    eng.cmd("GO")
    eng.cmd("GRA t")
    eng.cmd("GCV DXF %s.plt" % tag)
    cands = [os.path.join(eng.dir, "%s.dxf" % tag), os.path.join(eng.dir, "%s_P%d.dxf" % (tag, zoom))]
    f = next((c for c in cands if os.path.isfile(c)), None)
    if not f:
        raise LayoutError("CODE V 没有生成 DXF（%s）" % path)
    return open(f, encoding="latin-1").read()


def run_codev(lens_files, fields=None, zoom=1, ray_ext=12.0, log=None, margin_mm=0.0):
    """-> list of dict(dxf=<text>, lis=<text>, fields=[...], sd=[MAP per surface]) for each .len, using one engine.
    margin_mm > 0 adds dxf_flat / sd_flat: a second VIE of the same (temporary) lens with CIR = MAP + margin on every lens
    surface (cover glass and stop untouched), so the flat-rim drawing has CODE V's exact surface profiles out to the wider
    aperture instead of an extrapolation. The rays are the same: they stay inside MAP."""
    res = []
    eng = CodeV()
    try:
        for i, path in enumerate(lens_files):
            stem = "l%d" % i
            shutil.copyfile(path, os.path.join(eng.dir, stem + ".len"))
            eng.cmd("RES " + stem)
            lis = eng.cmd("LIS", check=False)
            sd = _semi_apertures(eng)                  # before ZOO 1: MAP is the largest over all focus / zoom positions
            sel, n, heights = pick_fields(lis, fields)
            if zoom == 1:
                eng.cmd("ZOO 1", check=False)          # only position 1 -> one DXF instead of one per focus state
            item = dict(dxf=_vie_dxf(eng, stem + "_v", sel, n, ray_ext, zoom, path), lis=lis, fields=sel, heights=heights,
                        n_fields=n, sd=sd)
            if margin_mm and sd:
                plates = _plate_surfaces(lis)
                lens_surf = sorted({x for s, _g in glass_surfaces(lis) for x in (s, s + 1)} - plates)
                sd_flat = list(sd)
                for s in lens_surf:
                    if 0 < s <= len(sd) and sd[s - 1] > 0:
                        sd_flat[s - 1] = sd[s - 1] + margin_mm
                item["codev_style"] = []
                if NEGATIVE_SMALL_SURFACE == "curve":  # negative elements: the smaller air-facing surface goes on along its
                    try:                               # curve toward the element's outer radius
                        g0 = attach_glass(parse_layout(item["dxf"]), lis)
                        item["codev_style"] = _codev_style_surfaces(g0, sd)
                    except LayoutError:
                        item["codev_style"] = []
                item["steep_min"] = {}
                for s, semi in item["codev_style"]:
                    item["steep_min"][s] = sd_flat[s - 1]         # never shorter than the plain flat-rim drawing
                    sd_flat[s - 1] = semi + margin_mm              # CODE V draws the curve this far; flat_rims cuts it where it gets steep
                for s in lens_surf:
                    if 0 < s <= len(sd) and sd[s - 1] > 0:
                        eng.cmd("CIR S%d %.4f" % (s, sd_flat[s - 1]), check=False)
                item["dxf_flat"] = _vie_dxf(eng, stem + "_w", sel, n, ray_ext, zoom, path)
                item["sd_flat"] = sd_flat
                item["margin_mm"] = margin_mm
            res.append(item)
            if log:
                log("%s: fields %s" % (os.path.basename(path), sel))
    finally:
        eng.close()
    return res


# --------------------------------------------------------------------- DXF ---

def read_dxf(text):
    L = text.split("\n")
    ents, cur, d = [], None, {}
    i = 0
    while i < len(L) - 1:
        c, v = L[i].strip(), L[i + 1].strip()
        i += 2
        if c == "0":
            if cur in ("LINE", "TEXT"):
                ents.append(d)
            cur, d = v, {"type": v}
        else:
            d.setdefault(c, []).append(v)
    if cur in ("LINE", "TEXT"):
        ents.append(d)
    out = []
    for e in ents:
        if e["type"] == "LINE":
            out.append(("LINE", e["8"][0], (float(e["10"][0]), float(e["20"][0]), float(e["11"][0]), float(e["21"][0]))))
        else:
            out.append(("TEXT", e["8"][0], e["1"][0]))
    return out


def chain(lines, tol=1e-6):
    polys, cur = [], None
    for x1, y1, x2, y2 in lines:
        if cur and abs(cur[-1][0] - x1) < tol and abs(cur[-1][1] - y1) < tol:
            cur.append((x2, y2))
        else:
            cur = [(x1, y1), (x2, y2)]
            polys.append(cur)
    return polys


def parse_layout(dxf_text):
    """Raw CODE V VIE DXF -> elements, stop ticks, image plane, rays per field layer, axis row, scale (plot-in per lens-in)."""
    ents = read_dxf(dxf_text)
    P = chain([p for k, lay, p in ents if k == "LINE" and lay == "0"])

    def span(p):
        return abs(p[-1][1] - p[0][1])

    def V(p):
        return span(p) > 1e-4 and (max(a for a, b in p) - min(a for a, b in p)) < 0.6 * span(p)

    def H(p):
        return len(p) == 2 and abs(p[-1][1] - p[0][1]) < 1e-6

    def E(p):                  # rim edge: a straight 2-point line, horizontal or slanted (surfaces of one element with different CIR)
        return len(p) == 2 and not V(p)

    def up(p):
        return p[::-1] if p[0][1] > p[-1][1] else p

    elems, ticks, rest, k = [], [], [], 0
    while k < len(P):
        j = k + 2
        extra = []
        while j < len(P) and len(P[j]) == 2 and V(P[j]) and len(extra) < 2:     # a surface clipped by a small CIR: CODE V adds a short straight rim piece
            extra.append(P[j])
            j += 1
        if k + 1 < len(P) and j + 1 < len(P) and V(P[k]) and V(P[k + 1]) and E(P[j]) and E(P[j + 1]):
            f, b = up(P[k]), up(P[k + 1])
            for ex in extra:
                ex = up(ex)
                best = None
                for name, prof in (("f", f), ("b", b)):
                    for end in (0, -1):
                        for exend in (0, -1):
                            dd = abs(prof[end][0] - ex[exend][0]) + abs(prof[end][1] - ex[exend][1])
                            if best is None or dd < best[0]:
                                best = (dd, name, end, exend)
                _, name, end, exend = best
                if name == "f":
                    f = (ex + f) if end == 0 else (f + ex)
                else:
                    b = (ex + b) if end == 0 else (b + ex)
            elems.append((up(f), up(b)))               # front, back (edges are implied by the closed outline)
            k = j + 2
        elif V(P[k]):
            ticks.append(P[k])
            k += 1
        else:
            rest.append(P[k])
            k += 1
    if not elems or not rest:
        raise LayoutError("DXF 里认不出镜片轮廓（VIE 输出格式不对？）")
    axis_y = rest[0][0][1]
    half = max(abs(y - axis_y) for e in elems for y in (e[0][0][1], e[0][-1][1], e[1][0][1], e[1][-1][1]))
    # image plane: the right-most vertical line that crosses the axis. It can be taller than every lens element
    # (Leica M 35 APO: elements reach 12.1 mm, the image 21.6 mm), so pick it before the height filter below.
    across = [t for t in ticks if min(t[0][1], t[-1][1]) < axis_y < max(t[0][1], t[-1][1])]
    img = max(across, key=lambda t: t[0][0]) if across else None
    ticks = [t for t in ticks if t is not img and abs(t[0][1] - axis_y) <= half * 1.05]      # drops the page's scale-bar marks
    if img is None:
        img = ticks.pop()
    rays = {}
    for lay in ("1", "2", "3"):
        rays[lay] = chain([p for kk, ll, p in ents if kk == "LINE" and ll == lay])
    texts = [t[2] for t in ents if t[0] == "TEXT"]
    try:
        scale = float(texts[texts.index("Scale:") + 1])
    except (ValueError, IndexError):
        raise LayoutError("DXF 里没有 Scale 标注，没法换算成毫米")
    return dict(elems=elems, stop=ticks, img=img, axis_y=axis_y, rays=rays, scale=scale)


def attach_glass(g, lis, sd=None, sd_floor=None, steep_min=None, min_et=None):
    """glass names / surface numbers / cemented flags for the parsed elements. With sd (run_codev()[i]["sd"], the clear
    semi-aperture of every surface in mm, or sd_flat for the widened drawing) the element outlines are redrawn with flat rims,
    see flat_rims(); sd_floor = the plain clear apertures, below which a widened surface is never cut back."""
    gl = glass_surfaces(lis)
    if len(gl) != len(g["elems"]):
        raise LayoutError("镜片数对不上：LIS 里 %d 片玻璃，DXF 里 %d 个镜片（反射面 / 非序列系统暂不支持）" % (len(gl), len(g["elems"])))
    g["glass"] = [x[1].split("_")[0] for x in gl]
    g["surf"] = [x[0] for x in gl]
    g["cem"] = [gl[i + 1][0] == gl[i][0] + 1 for i in range(len(gl) - 1)]      # next glass on the very next surface
    g["plate"] = [len(f) == 2 and len(b) == 2 for f, b in g["elems"]]            # flat-flat = filter / cover glass: no label
    if sd and min_et:
        min_edge(g, sd, min_et)                  # CODE V outlines, thin rims raised to min_et
    elif sd:
        flat_rims(g, sd, sd_floor, steep_min)
    return g


def _clip_y(prof, ya, semi):
    """surface profile (bottom -> top, plot inch) cut to |y - axis| <= semi; the two new end points are interpolated"""
    out = []
    for a, b in zip(prof, prof[1:]):
        da, db = a[1] - ya, b[1] - ya
        if abs(da) <= semi:
            out.append(a)
        for lim in (-semi, semi):
            if (da - lim) * (db - lim) < 0:
                t = (lim - da) / (db - da)
                out.append((a[0] + t * (b[0] - a[0]), ya + lim))
    if abs(prof[-1][1] - ya) <= semi:
        out.append(prof[-1])
    out.sort(key=lambda q: q[1])
    return out


def _x_at(prof, y):
    """x of a profile (bottom -> top) at height y; None outside it"""
    for a, b in zip(prof, prof[1:]):
        if a[1] <= y <= b[1]:
            return a[0] if b[1] == a[1] else a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1])
    return None


def _first_contact(back, front, ya, h, steps=200):
    """lowest height above the axis (plot units, <= h) at which the front profile of the next element reaches the back profile
    of this one (gap <= 0); None when they stay apart up to h"""
    prev = None
    for n in range(steps + 1):
        y = ya + h * n / steps
        xa, xb = _x_at(back, y), _x_at(front, y)
        if xa is None or xb is None:
            continue
        gap = xb - xa
        if gap <= 0:
            if prev is None:
                return y - ya
            (y0, g0) = prev                          # interpolate the crossing between the last two samples
            return (y0 + (y - y0) * g0 / (g0 - gap)) - ya
        prev = (y, gap)
    return None


def _steep_height(prof, ya, slope=1.0):
    """height above the axis (plot units) where an upper-half profile first gets steeper than `slope` (|dx/dy|, 1 = 45 deg to
    the axis); None when it never does"""
    p = sorted((q for q in prof if q[1] >= ya - 1e-12), key=lambda q: q[1])
    for a, b in zip(p, p[1:]):
        dy = b[1] - a[1]
        if dy > 1e-12 and abs(b[0] - a[0]) / dy >= slope:
            return a[1] - ya
    return None


def flat_rims(g, sd_mm, sd_floor=None, steep_min=None):
    """Redraw every element the way optical drawings (and lens-bench) show it: a surface follows its sag only inside its own clear
    semi-aperture, then goes straight out, perpendicular to the axis, to the element's outer radius = the larger of its two
    semi-apertures; the rim is a line parallel to the axis. CODE V's VIE instead continues both surfaces along their curves to a
    common oversized rim, which gives the positive elements of cemented groups knife edges (Meike 35/1.2 MIX: L5, L7, L10, L12).

    sd_mm[s - 1] = semi-aperture to draw surface s to, in mm (run_codev()[i]["sd"], or "sd_flat" = clear aperture + margin).
    With sd_floor (the plain clear apertures) a widened surface that would run into the facing surface of an air-spaced neighbour
    is cut back to the height where the two touch, never below its clear aperture (lens-bench clamps the same way).
    Adds g["od"] (outer radius per element, mm), g["edge"] (rim thickness per element, mm) and g["overlaps"] ([(element, next
    element, gap mm)] where two air-spaced neighbours run into each other inside their clear apertures: fix the apertures in
    CODE V then, see 结构图规范.md), g["clamped"] ([(element, next element, height mm)] for the cut-back pairs)."""
    k, ya = g["scale"] / IN_MM, g["axis_y"]
    orig = list(g["elems"])
    semis_all = []
    for i in range(len(orig)):
        s = g["surf"][i]
        semis = [sd_mm[j] * k if 0 <= j < len(sd_mm) else 0.0 for j in (s - 1, s)]
        if steep_min and min(semis) > 0:
            # a negative element's small surface (author: 「负镜的小口径那一个表面可以参考code v的风格」) follows its curve
            # outward, but only while it is flatter than 45 deg; carried all the way to the rim a strongly curved concave
            # surface turns into a spike (「不行啊，直接变成尖刺了」, 25 MIX L1). The rest of the height is a short radial step.
            for j, surf in enumerate((s, s + 1)):
                if surf in steep_min:
                    h = _steep_height(orig[i][j], ya)
                    if h is not None:
                        semis[j] = max(steep_min[surf] * k, min(semis[j], h))
        semis_all.append(None if min(semis) <= 0 or g["plate"][i] else semis)
    g["clamped"] = []
    if sd_floor:
        for i in range(len(orig) - 1):
            if g["cem"][i] or semis_all[i] is None or semis_all[i + 1] is None:
                continue
            h = min(semis_all[i][1], semis_all[i + 1][0])
            y = _first_contact(orig[i][1], orig[i + 1][0], ya, h)
            if y is None:
                continue
            y = max(y - 0.02 * k, 0.0)                         # stop a hairline short of the contact
            s1, s2 = g["surf"][i] + 1, g["surf"][i + 1]
            floors = [sd_floor[s - 1] * k if 0 < s <= len(sd_floor) else 0.0 for s in (s1, s2)]
            semis_all[i][1] = min(semis_all[i][1], max(y, floors[0]))
            semis_all[i + 1][0] = min(semis_all[i + 1][0], max(y, floors[1]))
            g["clamped"].append((i + 1, i + 2, round(y / k, 3)))
    od, edge = [], []
    for i, (f, b) in enumerate(orig):
        if semis_all[i] is None:                               # no aperture known for one side, or a cover glass / filter (its
            #                                                   aperture is arbitrary, often smaller than the image): keep CODE V's outline
            od.append(max(abs(q[1] - ya) for q in list(f) + list(b)) / k)
            edge.append((b[-1][0] - f[-1][0]) / k)
            continue
        semis = semis_all[i]
        R = max(semis)
        new = []
        for prof, semi in zip((f, b), semis):
            p = _clip_y(prof, ya, semi)
            if len(p) < 2:
                p = list(prof)
            if max(q[0] for q in p) - min(q[0] for q in p) < 1e-9:        # plane surface: one straight line, rim included
                p = [(p[0][0], ya - R), (p[-1][0], ya + R)]
            elif R > semi * (1 + 1e-9):
                p = [(p[0][0], ya - R)] + p + [(p[-1][0], ya + R)]
            new.append(p)
        g["elems"][i] = (new[0], new[1])
        od.append(R / k)
        edge.append((new[1][-1][0] - new[0][-1][0]) / k)
    g["od"], g["edge"] = od, edge
    g["overlaps"] = []
    for i in range(len(g["elems"]) - 1):
        if g["cem"][i]:
            continue
        back, front = g["elems"][i][1], g["elems"][i + 1][0]
        h = min(od[i], od[i + 1]) * k
        gaps = []
        for n in range(41):
            y = ya - h + 2 * h * n / 40.0
            xa, xb = _x_at(back, y), _x_at(front, y)
            if xa is not None and xb is not None:
                gaps.append((xb - xa) / k)
        if gaps and min(gaps) < -0.01:
            g["overlaps"].append((i + 1, i + 2, round(min(gaps), 3)))
    return g


MIN_EDGE_MM = 1.0         # CODE V outlines with a minimum edge thickness (author 2026-12-05:「CODE V 原样最好，但三胶合绘图不好，
#                           正镜边缘太薄，ET大于1mm才看起来比较好」)
UNCOVERED_CEMENT = "step"  # a cemented surface left uncovered above a lowered partner, when it runs outward and would meet the
#                           rim in a knife edge (35 MIX L11 behind the lowered L12, author 2026-12-06:「三胶合负镜有问题啊，也是口径比
#                           后面正镜大出现锐角边了」): "step" = a step perpendicular to the axis at the partner's rim (CODE V draws a
#                           negative element's smaller surface the same way); "lower" = lower that element to the partner's rim as
#                           well when its clear apertures allow (else step); "none" = leave it


def _runs_outward(prof, ya, lo, hi, outward, eps):
    """True when a surface profile between heights lo and hi above the axis (plot units) moves away from its own glass
    (outward = +1 for a back surface, -1 for a front surface), so that it meets the rim at an acute angle"""
    xa, xb = _x_at(prof, ya + lo), _x_at(prof, ya + hi * (1 - 1e-9))
    return xa is not None and xb is not None and (xb - xa) * outward > eps


def _step_surface(prof, ya, lo, outward):
    """the part of a surface profile beyond |y - axis| = lo pulled back to a step perpendicular to the axis: x never goes
    further outward (away from the element's glass) than it is at height lo on that side"""
    x_lo = {s: _x_at(prof, ya + s * lo) for s in (-1, 1)}
    out = list(_clip_y(prof, ya, lo))
    for x, y in prof:
        d = y - ya
        if abs(d) > lo:
            x0 = x_lo[1 if d > 0 else -1]
            if x0 is not None:
                x = min(x, x0) if outward > 0 else max(x, x0)
            out.append((x, y))
    out.sort(key=lambda q: q[1])
    return out


def min_edge(g, sd_mm, min_et=MIN_EDGE_MM, uncovered=None):
    """Keep CODE V's own outlines, except where an element's rim would be thinner than min_et (positive elements, above all
    in cemented groups, which VIE carries to the group's common rim): there both surfaces are cut at the height where the
    element is exactly min_et thick, never below the element's clear apertures, and the rim is a line parallel to the axis
    at that height. A cemented surface that this leaves uncovered is treated as UNCOVERED_CEMENT says (uncovered= overrides).
    Adds g["od"], g["edge"] (mm per element), g["et_cut"] ([(element, rim height mm, edge mm)]) and g["cement_step"]
    ([(element, from mm, to mm)] steps drawn on uncovered cemented surfaces)."""
    uncovered = uncovered or UNCOVERED_CEMENT
    k, ya = g["scale"] / IN_MM, g["axis_y"]
    elems = list(g["elems"])
    n_el = len(elems)

    def thick(i, y):
        f, b = elems[i]
        xa, xb = _x_at(f, ya + y), _x_at(b, ya + y)
        return None if xa is None or xb is None else (xb - xa) / k

    tops, floors, caps = [], [], []
    for i, (f, b) in enumerate(elems):
        top = max(abs(q[1] - ya) for q in list(f) + list(b))
        s = g["surf"][i]
        floor = max(sd_mm[s - 1], sd_mm[s]) * k if 0 < s < len(sd_mm) else 0.0    # never cut into a clear aperture
        cap = top
        t_top = thick(i, top * (1 - 1e-9))
        if not g["plate"][i] and t_top is not None and t_top < min_et:
            n, prev, ystar = 400, None, 0.0
            for j in range(n + 1):
                y = top * j / n
                t = thick(i, y)
                if t is None:
                    break
                if t < min_et:
                    if prev is not None:                      # interpolate the height where the thickness is min_et
                        y0, t0 = prev
                        ystar = y0 + (y - y0) * (t0 - min_et) / (t0 - t)
                    break
                prev, ystar = (y, t), y
            cap = max(min(ystar, top), floor)
        tops.append(top)
        floors.append(floor)
        caps.append(cap)
    # cemented groups keep one common rim as CODE V draws them: the highest height at which every element of the group still
    # has min_et of edge (caps), but not below any clear aperture of the group; an element that cannot reach min_et there
    # is lowered on its own (to its cap, which is never below its own clear aperture)
    groups, cur = [], [0]
    for i in range(1, n_el):
        if g["cem"][i - 1]:
            cur.append(i)
        else:
            groups.append(cur)
            cur = [i]
    groups.append(cur)
    heights = list(tops)
    for grp in groups:
        if all(caps[i] >= tops[i] for i in grp):
            continue                                          # nothing too thin: CODE V's outline untouched
        common = max(min(caps[i] for i in grp), max(floors[i] for i in grp))
        for i in grp:
            heights[i] = min(tops[i], common, caps[i]) if caps[i] < common else min(tops[i], common)
    # a cemented surface left uncovered above a lowered partner: (taller element, side, partner) for every such pair whose
    # surface runs outward between the two rims (else the corner is obtuse and nothing needs doing)
    eps = 0.01 * k

    def wedges():
        out = []
        for i in range(n_el - 1):
            if not g["cem"][i] or abs(heights[i] - heights[i + 1]) < 1e-9:
                continue
            j, p, side = (i, i + 1, 1) if heights[i] > heights[i + 1] else (i + 1, i, -1)
            prof = elems[j][1] if side > 0 else elems[j][0]
            if _runs_outward(prof, ya, heights[p], heights[j], side, eps):
                out.append((j, side, p))
        return out

    if uncovered == "lower":
        for _ in range(n_el):
            changed = False
            for j, side, p in wedges():
                if heights[p] >= floors[j] - 1e-9:            # its clear apertures fit under the partner's rim
                    heights[j], changed = heights[p], True
            if not changed:
                break
    steps = wedges() if uncovered in ("step", "lower") else []
    od, edge, cut, stepped = [], [], [], []
    for i, (f, b) in enumerate(elems):
        h = heights[i]
        if h < tops[i] * (1 - 1e-9):
            g["elems"][i] = (_clip_y(f, ya, h), _clip_y(b, ya, h))
    for j, side, p in steps:
        f, b = g["elems"][j]
        if side > 0:
            g["elems"][j] = (f, _step_surface(b, ya, heights[p], 1))
        else:
            g["elems"][j] = (_step_surface(f, ya, heights[p], -1), b)
        stepped.append((j + 1, round(heights[p] / k, 2), round(heights[j] / k, 2)))
    elems = list(g["elems"])
    for i in range(n_el):
        h = heights[i]
        if h < tops[i] * (1 - 1e-9):
            cut.append((i + 1, round(h / k, 2), round(thick(i, h * (1 - 1e-9)) or 0.0, 2)))
        od.append(h / k)
        t = thick(i, h * (1 - 1e-9))
        edge.append(t if t is not None else 0.0)
    g["od"], g["edge"], g["et_cut"], g["cement_step"] = od, edge, cut, stepped
    return g


def cement_line(g, i):
    """the cemented surface between element i and i + 1 (0-based): where both are flat-rimmed, only as far out as the smaller one"""
    prof = g["elems"][i][1]
    if g.get("od"):
        prof = _clip_y(prof, g["axis_y"], min(g["od"][i], g["od"][i + 1]) * g["scale"] / IN_MM) or prof
    return prof


# --------------------------------------------------------------------- SVG ---

def elem_poly(front, back):
    return list(front) + list(back)[::-1]


class Frame:
    """plot-inch -> canvas px. Same px/mm for every lens, image planes aligned at x_img, axis on row y0."""

    def __init__(self, g, px_per_mm=14.3, x_img=1832.0, y0=540.0):
        self.k = px_per_mm * IN_MM / g["scale"]
        self.ximg, self.ya, self.x_img, self.y0 = g["img"][0][0], g["axis_y"], x_img, y0

    def __call__(self, x, y):
        return (self.x_img + (x - self.ximg) * self.k, self.y0 - (y - self.ya) * self.k)


def _path(pts, tf, close=False):
    return " ".join(("M" if i == 0 else "L") + ("%.1f %.1f" % tf(*p)) for i, p in enumerate(pts)) + (" Z" if close else "")


def _text_outline(text, size=29.0):
    """glyph outlines (matplotlib + Arial) so PNG/PDF render without font substitution; None if unavailable"""
    try:
        from matplotlib.font_manager import FontProperties
        from matplotlib.textpath import TextPath
        fp = FontProperties(fname=os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf"))
        tp = TextPath((0, 0), text, size=size, prop=fp)
    except Exception:
        return None
    d = []
    for v, c in tp.iter_segments():
        if c == 1:
            d.append("M %.2f %.2f" % tuple(v))
        elif c == 2:
            d.append("L %.2f %.2f" % tuple(v))
        elif c == 3:
            d.append("Q %.2f %.2f %.2f %.2f" % tuple(v))
        elif c == 4:
            d.append("C %.2f %.2f %.2f %.2f %.2f %.2f" % tuple(v))
        elif c == 79:
            d.append("Z")
    return " ".join(d)


def label_positions(g, tf, pad=0.0, align=False, lead=42.0):
    """label anchors for every lens element: x (arrow), ytop (arrow tip), extra (lift), name; heights relaxed so nothing overlaps"""
    C, S, FS = math.cos(math.radians(50)), math.sin(math.radians(50)), 29.0
    L = []
    for i, (f, b) in enumerate(g["elems"]):
        if g["plate"][i]:
            continue
        pf, pb = tf(*f[-1]), tf(*b[-1])          # the two ends of the element's top edge (profiles run bottom -> top)
        L.append(dict(i=i, x=(pf[0] + pb[0]) / 2, ytop=min(pf[1], pb[1]), lead=lead, extra=0.0, name=g["glass"][i], n=len(g["glass"][i]) * FS * 0.62))

    def geom(l):
        yb = l["ytop"] - lead - l["extra"]
        x = l["x"]
        lead = [(x, l["ytop"] - 14), (x, yb), (x + 16, yb - 16)]
        sx, sy = x + 22 - 7.7, yb - 12 - 6.4
        txt = [(sx + t * C, sy - t * S) for t in [k * l["n"] / 12 for k in range(13)]]
        lp = [(p[0] + (q[0] - p[0]) * k / 10, p[1] + (q[1] - p[1]) * k / 10) for p, q in zip(lead, lead[1:]) for k in range(11)]
        return lp, txt

    def hit(a, b, r):
        r2 = r * r
        return any((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 < r2 for p in a for q in b)

    if align:      # every elbow on one row: the arrows get as long as needed, the texts form clean parallel stripes
        row = min(l['ytop'] for l in L) - lead
        for l in L:
            l['extra'] = l['ytop'] - lead - row
        return L
    G = [geom(l) for l in L]
    for _ in range(80):
        moved = False
        for i in range(len(L)):
            for j in range(len(L)):
                if i != j and (hit(G[i][1], G[j][0], 20 + pad) or (i < j and hit(G[i][1], G[j][1], 26 + pad))):
                    L[i]["extra"] += 34
                    G[i] = geom(L[i])
                    moved = True
        if not moved:
            break
    return L


def _labels(g, tf, font, outline):
    """white text rotated -50 deg above each element, bent arrow down to its top edge"""
    C, S = math.cos(math.radians(50)), math.sin(math.radians(50))
    L = label_positions(g, tf, align=True)
    o = ['<g id="glass_labels" font-family="%s" font-size="29" fill="#FFFFFF">' % font]
    for l in L:
        x, ya = l["x"], l["ytop"]
        yb = ya - 42 - l["extra"]
        o.append('<g id="label_E%02d">' % (l["i"] + 1))
        o.append('<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f" fill="none" stroke="#FFFFFF" stroke-width="3"/>' % (x, ya - 14, x, yb, x + 22 * C, yb - 22 * S))
        o.append('<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f Z" fill="#FFFFFF"/>' % (x - 8, ya - 14, x + 8, ya - 14, x, ya))
        d = _text_outline(l["name"]) if outline else None
        if d:
            o.append('<path transform="translate(%.1f %.1f) rotate(-50) scale(1 -1)" d="%s"/>' % (x + 27 * C + 7.7, yb - 27 * S + 6.4, d))
        else:
            o.append('<text transform="translate(%.1f %.1f) rotate(-50)">%s</text>' % (x + 27 * C + 7.7, yb - 27 * S + 6.4, l["name"]))
        o.append("</g>")
    o.append("</g>")
    return "\n".join(o)


def make_svg(g, tf, labels=False, title="", outline=False):
    font = "Helvetica Neue, Helvetica, Arial, sans-serif"
    o = ['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">', "<title>%s</title>" % title,
         '<g id="lens_elements" fill="#6C6C6C" stroke="none">']
    for i, (f, b) in enumerate(g["elems"]):
        o.append('<path id="E%02d_%s" d="%s"/>' % (i + 1, g["glass"][i], _path(elem_poly(f, b), tf, True)))
    o.append("</g>")
    o.append('<g id="cemented_surfaces" fill="none" stroke="#FFFFFF" stroke-opacity="0.45" stroke-width="1.3" stroke-linejoin="round">')
    o += ['<path d="%s"/>' % _path(cement_line(g, i), tf) for i, c in enumerate(g["cem"]) if c]
    o.append("</g>")
    x0 = min(p[0][0] for lay in g["rays"].values() for p in lay)
    a, e = tf(x0, g["axis_y"]), tf(g["img"][0][0], g["axis_y"])
    o.append('<g id="rays" fill="none" stroke="#E6E6E6" stroke-opacity="0.85" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round">')
    o.append('<path id="axis_ray" d="M %.1f %.1f L %.1f %.1f"/>' % (a[0], a[1], e[0], e[1]))
    for lay, nm in zip(g["ray_layers"], ("F1_on_axis", "F2_mid", "F3_full")):
        o += ['<path id="ray_%s_%d" d="%s"/>' % (nm, j + 1, _path(p, tf)) for j, p in enumerate(g["rays"][lay])]
    o.append("</g>")
    o.append('<g id="stop" fill="none" stroke="#FFFFFF" stroke-opacity="0.9" stroke-width="2">')
    o += ['<path d="%s"/>' % _path(t, tf) for t in g["stop"]]
    o.append("</g>")
    o.append('<g id="image_plane" fill="none" stroke="#E6E6E6" stroke-opacity="0.85" stroke-width="1.6"><path d="%s"/></g>' % _path(g["img"], tf))
    if labels:
        o.append(_labels(g, tf, font, outline))
    o.append("</svg>")
    return "\n".join(o)


def _seg_dist(p, a, b):
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def surface_footprint(g, prof):
    """largest |y - axis| (plot inch) at which one of the drawn rays hits the surface profile `prof`"""
    best = 0.0
    for lay in g["rays"].values():
        for r in lay:
            for q in r:
                if min(_seg_dist(q, prof[i], prof[i + 1]) for i in range(len(prof) - 1)) < 0.004:
                    best = max(best, abs(q[1] - g["axis_y"]))
    return best


def limit_semi(g, elem, side, margin_mm=0.0):
    """cut an element's surface (side 0 = front, 1 = back) to the height of the drawn rays on it (+ margin): the clear aperture a designer
    would set to the ray footprint. The element outline follows, so neighbouring elements stop touching at their rims."""
    prof = g["elems"][elem][side]
    k = g["scale"] / IN_MM                       # plot inch per mm
    semi = surface_footprint(g, prof) + margin_mm * k
    ya = g["axis_y"]
    out = []
    for i in range(len(prof) - 1):
        a, b = prof[i], prof[i + 1]
        for y in (ya - semi, ya + semi):
            pass
        da, db = a[1] - ya, b[1] - ya
        if abs(da) <= semi and not out:
            out.append(a)
        elif abs(da) <= semi:
            out.append(a)
        if (abs(da) <= semi) != (abs(db) <= semi) or (abs(da) > semi and abs(db) > semi and da * db < 0):
            for lim in (-semi, semi):
                if (da - lim) * (db - lim) < 0:
                    t = (lim - da) / (db - da)
                    out.append((a[0] + t * (b[0] - a[0]), ya + lim))
    if abs(prof[-1][1] - ya) <= semi:
        out.append(prof[-1])
    out.sort(key=lambda q: q[1])
    e = list(g["elems"][elem])
    e[side] = out
    g["elems"][elem] = tuple(e)
    return semi / k


def make_svg_ppt(g, tf, title=""):
    """SVG made for copy-paste into PowerPoint: cropped to the drawing, units in pt (1 unit = 1 slide point at 1920x1080, so it lands
    at true size, 14.3 pt/mm), right edge = image plane, vertical centre = optical axis. Returns (svg, info) with the position
    that puts it where the full-page SVG would be: Left = left, Top = top (both in pt)."""
    pts = [tf(*q) for f, b in g["elems"] for q in elem_poly(f, b)]
    pts += [tf(*q) for lay in g["rays"].values() for r in lay for q in r]
    pts += [tf(*q) for t in g["stop"] for q in t] + [tf(*q) for q in g["img"]]
    x0 = min(p[0] for p in pts) - 2.0
    x1 = tf.x_img + 1.2
    x0 = max(x0, x1 - 1900.0)             # PowerPoint shrinks anything wider than the slide on insert: the far ends of the incoming rays are cut instead
    half = max(abs(p[1] - tf.y0) for p in pts) + 2.0
    w, h = x1 - x0, 2 * half
    svg = make_svg(g, tf, False, title)
    head = '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080">'
    new = '<svg xmlns="http://www.w3.org/2000/svg" width="%.1fpt" height="%.1fpt" viewBox="%.1f %.1f %.1f %.1f">' % (w, h, x0, tf.y0 - half, w, h)
    return svg.replace(head, new, 1), dict(width_pt=round(w, 1), height_pt=round(h, 1), left_pt=round(x0, 1), top_pt=round(tf.y0 - half, 1))


# --------------------------------------------------------------------- DXF out ---

def make_dxf_mm(g):
    """1:1 mm drawing (x along the axis from the first surface vertex, y up) as an R12 ASCII DXF: opens in any CAD program."""
    k, ya = IN_MM / g["scale"], g["axis_y"]
    f0, xv = g["elems"][0][0], None
    for (x1, y1), (x2, y2) in zip(f0, f0[1:]):
        if (y1 - ya) * (y2 - ya) <= 0 and y1 != y2:
            xv = x1 + (x2 - x1) * (ya - y1) / (y2 - y1)
            break
    if xv is None:
        xv = f0[0][0]
    t = lambda p: ((p[0] - xv) * k, (p[1] - ya) * k)
    layers = (("LENS", 7), ("CEMENT", 8), ("RAYS_F1_ONAXIS", 1), ("RAYS_F2_MID", 3), ("RAYS_F3_FULL", 5),
              ("STOP", 2), ("IMAGE_PLANE", 6), ("AXIS", 8), ("GLASS_TEXT", 7))
    o = ["0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(layers))]
    for n, c in layers:
        o += ["0", "LAYER", "2", n, "70", "0", "62", str(c), "6", "CONTINUOUS"]
    o += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]

    def poly(layer, pts, closed=False):
        o.extend(["0", "POLYLINE", "8", layer, "66", "1", "70", "1" if closed else "0"])
        for x, y in pts:
            o.extend(["0", "VERTEX", "8", layer, "10", "%.4f" % x, "20", "%.4f" % y, "30", "0"])
        o.extend(["0", "SEQEND", "8", layer])

    for i, (f, b) in enumerate(g["elems"]):
        pts = [t(p) for p in elem_poly(f, b)]
        poly("LENS", pts, True)
        top = max(pts, key=lambda q: q[1])
        o.extend(["0", "TEXT", "8", "GLASS_TEXT", "10", "%.4f" % top[0], "20", "%.4f" % (top[1] + 2), "30", "0",
                  "40", "1.8", "1", ("COVER " if g["plate"][i] else "") + g["glass"][i]])
    for i, c in enumerate(g["cem"]):
        if c:
            poly("CEMENT", [t(p) for p in cement_line(g, i)])
    for lay, name in zip(g["ray_layers"], ("RAYS_F1_ONAXIS", "RAYS_F2_MID", "RAYS_F3_FULL")):
        for p in g["rays"][lay]:
            poly(name, [t(q) for q in p])
    x0 = min(p[0][0] for lay in g["rays"].values() for p in lay)
    poly("AXIS", [t((x0, ya)), t((g["img"][0][0], ya))])
    for s in g["stop"]:
        poly("STOP", [t(q) for q in s])
    poly("IMAGE_PLANE", [t(q) for q in g["img"]])
    o += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(o) + "\n", dict(ttl_mm=round((g["img"][0][0] - xv) * k, 2), half_image_mm=round(abs(g["img"][-1][1] - g["img"][0][1]) / 2 * k, 2))


def render(svg_text, png=None, pdf=None):
    """PNG (2x, transparent) / PDF from an SVG string with PyMuPDF; returns the formats written"""
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            return []
    doc = fitz.open(stream=svg_text.encode("utf-8"), filetype="svg")
    done = []
    if png:
        doc[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=True).save(png)
        done.append("png")
    if pdf:
        open(pdf, "wb").write(doc.convert_to_pdf())
        done.append("pdf")
    return done


def _svg_image(svg_text, zoom=1.0):
    """SVG string -> PIL RGBA image (PyMuPDF); None when PyMuPDF / Pillow are missing"""
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        from PIL import Image
    except ImportError:
        return None
    pix = fitz.open(stream=svg_text.encode("utf-8"), filetype="svg")[0].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=True)
    return Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)


def make_compare_png(variants, path, zoom=1.0):
    """Both outline styles of one lens stacked on the slide grey (#2C2C2C), each with its label, so the author can pick one.
    variants = [(label, g, tf), ...]. Returns the path, or None when PyMuPDF / Pillow are missing."""
    from_svg = [(lab, _svg_image(make_svg(g, tf, False, lab, outline=True), zoom)) for lab, g, tf in variants]
    if any(im is None for _, im in from_svg):
        return None
    from PIL import Image, ImageDraw, ImageFont
    boxes = [im.getchannel("A").getbbox() for _, im in from_svg]
    y0, y1 = min(b[1] for b in boxes) - int(24 * zoom), max(b[3] for b in boxes) + int(24 * zoom)
    W, band = from_svg[0][1].width, y1 - y0
    head = int(56 * zoom)
    sheet = Image.new("RGB", (W, (band + head) * len(from_svg)), (0x2C, 0x2C, 0x2C))
    font = None
    for name in ("msyh.ttc", "msyhl.ttc", "simhei.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name), int(30 * zoom))
            break
        except OSError:
            continue
    d = ImageDraw.Draw(sheet)
    for k, (lab, im) in enumerate(from_svg):
        top = k * (band + head)
        d.text((int(40 * zoom), top + int(12 * zoom)), lab, fill=(0xFF, 0xFF, 0xFF), font=font)
        tile = Image.new("RGBA", (W, band), (0x2C, 0x2C, 0x2C, 255))
        tile.alpha_composite(im.crop((0, y0, W, y1)))
        sheet.paste(tile.convert("RGB"), (0, top + head))
    sheet.save(path)
    return path


# ------------------------------------------------------------------- driver ---

RIM_LABELS = {"codev_et": "A  CODE V 原样，边厚不足 %g mm 的镜片外缘降到边厚 %g mm",
              "flat": "A  平切口径（每面画到自身通光口径外 %g mm，外缘平切）", "codev": "B  CODE V 原样（各面延伸到同一外径）"}
RIM_KINDS = ("both", "codev_et", "codev", "flat")


def flat_source(run):
    """(dxf text, semi-apertures, floor, steep_min) for a flat-rim drawing: the widened VIE (CIR = MAP + margin) when
    run_codev made one; floor = the plain clear apertures (a widened surface is cut back where it would touch its neighbour,
    never below these); steep_min = {surface: shortest semi} for the negative elements' small surfaces that follow their curve
    until it gets steep (see flat_rims)"""
    if "dxf_flat" in run:
        return run["dxf_flat"], run["sd_flat"], run.get("sd"), run.get("steep_min") or None
    return run["dxf"], run.get("sd"), None, None


def export_layouts(lens_files, out_dir, fields=None, zoom=1, px_per_mm=14.3, labeled=True, formats=("svg", "dxf"),
                   names=None, log=None, rim="both", rim_margin_mm=FLAT_MARGIN_MM):
    """rim (one value for all lenses, or a list with one per lens):
    "codev_et" = CODE V's own outlines with every rim at least MIN_EDGE_MM thick (min_edge; the author's pick 2026-12-05:
        「CODE V 原样最好，但三胶合绘图不好，正镜边缘太薄，ET大于1mm才看起来比较好」);
    "codev" = CODE V's own outlines (surfaces continued to a common oversized rim);
    "flat" = every surface drawn rim_margin_mm beyond its own clear aperture with flat rims (flat_rims, lens-bench style);
    "both" (default; the author's rule 「以后镜头Layout两个版本都做吧。得对比看看再选择」) = "codev_et" under the usual names
        plus "codev" under <stem>_cv_*, and <stem>_layout_compare.png with both stacked."""
    rims = list(rim) if isinstance(rim, (list, tuple)) else [rim] * len(lens_files)
    t0 = time.time()
    lens_files = [os.path.normpath(p) for p in lens_files]
    for p in lens_files:
        if not os.path.isfile(p):
            raise LayoutError("找不到镜头文件：%s" % p)
    os.makedirs(out_dir, exist_ok=True)
    runs = run_codev(lens_files, fields=fields, zoom=zoom, log=log,
                     margin_mm=rim_margin_mm if any(r == "flat" for r in rims) else 0.0)
    t1 = time.time()
    results = []
    for i, (path, r) in enumerate(zip(lens_files, runs)):
        stem = (names[i] if names and i < len(names) else os.path.splitext(os.path.basename(path))[0])
        if rims[i] not in RIM_KINDS:
            raise LayoutError("rim 只能是 %s：%s" % (" / ".join(RIM_KINDS), rims[i]))
        variants = [("codev_et", stem), ("codev", stem + "_cv")] if rims[i] == "both" else [(rims[i], stem)]
        files, entry, drawn = [], None, []

        def put(name, text, mode="w"):
            p = os.path.join(out_dir, name)
            with open(p, mode, encoding=None if "b" in mode else "utf-8", newline="") as f:
                f.write(text)
            files.append(p)
            return p

        put("%s_CODEV_z%d.dxf" % (stem, zoom), r["dxf"])
        for kind, vstem in variants:
            if kind == "flat":
                dxf, sdv, floor, steep = flat_source(r)
                g = attach_glass(parse_layout(dxf), r["lis"], sdv, floor, steep)
            elif kind == "codev_et":
                g = attach_glass(parse_layout(r["dxf"]), r["lis"], r.get("sd"), min_et=MIN_EDGE_MM)
            else:
                g = attach_glass(parse_layout(r["dxf"]), r["lis"], None)
            used = sorted(l for l in g["rays"] if g["rays"][l])
            if len(used) != len(r["fields"]):
                # an on-axis field loses its chief ray in VIE, so layers can only be missing when fields were hidden by CODE V itself
                raise LayoutError("DXF 里的视场层 %s 和选的视场 %s 对不上" % (used, r["fields"]))
            g["ray_layers"] = used
            tf = Frame(g, px_per_mm=px_per_mm)
            label = {"flat": lambda: RIM_LABELS["flat"] % r.get("margin_mm", 0.0),
                     "codev_et": lambda: RIM_LABELS["codev_et"] % (MIN_EDGE_MM, MIN_EDGE_MM)}.get(kind, lambda: RIM_LABELS[kind])()
            drawn.append((label, g, tf))
            info = {}
            if "dxf" in formats:
                txt, info = make_dxf_mm(g)
                put("%s_layout_mm.dxf" % vstem, txt)
            want_raster = [f for f in ("png", "pdf") if f in formats]
            for lab in ([False, True] if labeled else [False]):
                suf = "_labeled" if lab else ""
                svg = make_svg(g, tf, lab, vstem + suf)
                if "svg" in formats:
                    put("%s_layout%s.svg" % (vstem, suf), svg)
                    if not lab:
                        ps, pinfo = make_svg_ppt(g, tf, vstem)
                        put("%s_layout_ppt.svg" % vstem, ps)
                        info["ppt_svg"] = pinfo
                if want_raster:
                    rs = make_svg(g, tf, lab, vstem + suf, outline=True)
                    png = os.path.join(out_dir, "%s_layout%s.png" % (vstem, suf)) if "png" in want_raster else None
                    pdf = os.path.join(out_dir, "%s_layout%s.pdf" % (vstem, suf)) if "pdf" in want_raster else None
                    for fmt, p in zip(render(rs, png, pdf), [x for x in (png, pdf) if x]):
                        files.append(p)
            if entry is None:                          # the first variant is the primary one (usual file names)
                entry = dict(lens=os.path.basename(path), elements=len(g["elems"]), cemented_after_element=[k + 1 for k, c in enumerate(g["cem"]) if c],
                             fields=r["fields"], field_heights=[r["heights"][k - 1] for k in r["fields"]] if r["heights"] else None,
                             glass=g["glass"], vie_scale=g["scale"],
                             rim=kind, et_cut=g.get("et_cut", []), cement_step=g.get("cement_step", []), outer_radius_mm=[round(x, 2) for x in g.get("od", [])],
                             rim_thickness_mm=[round(x, 2) for x in g.get("edge", [])], overlaps=g.get("overlaps", []),
                             clamped=g.get("clamped", []), margin_mm=r.get("margin_mm", 0.0) if kind == "flat" else 0.0,
                             codev_style_surfaces=[s for s, _m in r.get("codev_style", [])] if kind == "flat" else [], **info)
        if len(drawn) == 2:
            cmp_png = make_compare_png(drawn, os.path.join(out_dir, "%s_layout_compare.png" % stem))
            if cmp_png:
                files.append(cmp_png)
                entry["compare_png"] = cmp_png
        entry["variants"] = {kind: vstem for kind, vstem in variants}
        entry["files"] = files
        results.append(entry)
    return dict(lenses=results, out_dir=out_dir, canvas="1920x1080, %.1f px/mm, image plane at x=1832, axis at y=540 (page centre line)" % px_per_mm,
                seconds=dict(codev=round(t1 - t0, 1), drawing=round(time.time() - t1, 1)))
