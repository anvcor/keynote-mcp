# -*- coding: utf-8 -*-
r"""裁切框会不会切到东西（12-09 4K 切字）：按原图的墨迹判断，不靠 PDF 文字层 / OCR 的行框。

来历：《光学设计方法史》的 `animation\crop_guard.py`，全片 5 章的素材页（扫描文献页、引文条、线图）共用，2026-12-10 收进本目录。
下面提到的镜号、页码都是那一期的。只依赖 numpy、Pillow、scipy，不依赖 manim，场景外的预处理脚本也能用。

最小用法（场景文件里，图是反相后的透明底亮字 PNG）：
    from PIL import Image
    import crop_guard
    GUARD = crop_guard.Guard(lambda name: Image.open(IMG_DIR / name))
    crop = GUARD("brixner1963_p1331.png", (0.08, 0.41, 0.92, 0.47), req=(0.42, 0.46))   # 归一化 (u0, v0, u1, v1)
    # 框干净就原样返回；切到半行字、贴着别的行的字头时，挪到行间空隙（req 那几行一定整行保留）
全片排查：对每次裁切调 edge_issues(ink_of(img), box)，列出 cut / touch / fragment（那一期的 `对时\crop_audit.py` 就是这样出 crop_audit.md 的）。

作者看 4K 片段（第三章 P3-S10 Brixner 1963、P3-S16 Meiron 1965、P3-S20 宮本 1964）：
引文条上下切到半行字、边上留着下一行的字头小点、线图被裁成直边。根因是 region() 用文字层的行框定上下边，
而扫描 PDF 的文字层和印出来的墨迹差了小半行（Brixner p.1331 差 10 px / 36 px 行距），
再加上 _quiet() 找“墨最少的行”时容许 2 % 的墨，于是刀口落在下伸笔画、字头上。

这里只看图本身：透明底亮字（alpha = 墨）。
  ink_of(img)                 alpha（0–1）；没有透明通道的照片返回 None（不查）
  lines_of(a, c0, c1)         这几列里的“行”：逐行投影找出有墨的行带，细带（i 的点、字头）并进相邻的行
  edge_issues(a, box)         裁切框四条边：cut = 笔画跨过刀口；touch = 墨碰到图边（预处理图自己的边）；
                              fragment = 贴边有一条很细的墨带（别的行的字头 / 下伸笔画 / 碎点）
  fix_rows(a, box, req)       上下边挪到行间空隙：req（被引的行，像素行号区间）所在的行要整行，其余被刀口切到的行
                              大半在框里就整行带上，否则整行去掉；左右边挪到没有墨的列
  guard(a, box, req)          box 干净就原样返回（已经出过 4K 的镜头不变），不干净才 fix_rows → nudge_rows；
                              修坏了（比被引的行还矮）就退回原框只做小挪动
  nudge_rows(a, box)          fix_rows 后仍有几个像素的笔画尖跨刀口时，在 ±0.6 % 图高内挪到刀口不切笔画的那一行（第四章分支的 _nudge）
  _drop_bars                  装订线阴影 / 页边黑条（反相后是竖亮条）不算字：分行前抹掉，左右刀口挪到亮条外面（12-10，Wynne & Wormell p.1237）
  fit_art / apply_mask        线图：框按连通域扩到整张图完整，框里别的墨（邻行字、图注、邻图线头、噪点）抹掉
  Guard                       场景里用的包装（region / pic 里调）；CROP_GUARD_OFF=1 时不动框（排查取“修前”用）
  specks(a)                   孤立的小墨点（扫描噪点）：几个像素、离主体远
12-10 改过：lines_of 的中位行高改取全部高 ≥ 3 px 的带（第五章分支发现：栏里有大图时原来的取法把正文行全并成一块）。
box 一律是像素 (x0, y0, x1, y1)，同 PIL crop（含 x0/y0，不含 x1/y1）。
"""
import numpy as np

T_INK = 0.25            # alpha 超过它算墨
EDGE_K = 2              # 刀口里外各看几行 / 几列像素


def ink_of(im):
    """PIL 图 → alpha（float32，0–1）。没有透明通道（照片）返回 None。"""
    if im.mode in ("RGBA", "LA", "PA"):
        return np.asarray(im.getchannel("A"), dtype=np.float32) / 255.0
    if im.mode == "P" and "transparency" in im.info:
        return np.asarray(im.convert("RGBA").getchannel("A"), dtype=np.float32) / 255.0
    return None


def _runs(mask):
    """布尔序列里 True 的连续段 [(s, e)]（e 不含）。"""
    m = np.concatenate([[False], np.asarray(mask, bool), [False]])
    d = np.diff(m.astype(np.int8))
    s = np.where(d == 1)[0]
    e = np.where(d == -1)[0]
    return list(zip(s.tolist(), e.tolist()))


def row_counts(a, c0, c1, r0=0, r1=None):
    r1 = a.shape[0] if r1 is None else r1
    return (a[r0:r1, max(0, c0):min(a.shape[1], c1)] > T_INK).sum(axis=1)


def lines_of(a, c0, c1, empty=None):
    """c0–c1 这几列里的行：[(s, e)]（像素行号，e 不含）。
    一行像素里墨点 ≤ empty（默认列宽的 0.3 %，至少 1）算空行；细带（高 < 0.4 × 中位行高）并进离它近的那一行
    （间隙 < 0.6 × 中位行高时），否则单独留着（横线、孤立的小点）。"""
    cnt = row_counts(a, c0, c1)
    if empty is None:
        empty = max(1, int(round(0.003 * (c1 - c0))))
    bs = _runs(cnt > empty)
    if not bs:
        return []
    hs = np.array([e - s for s, e in bs])
    # 12-10：中位行高取全部高 ≥ 3 px 的带（原来只取“高 ≥ 最高一带 0.4 倍”的带：同一栏里有大图 / 方框时中位行高成了图高，
    # 正文行全被当成细带并成一整块——第五章分支 V-P02 Feder 1962 p.183 发现，见 ch5_today/check/notes_cropfix.md）
    med = float(np.median(hs[hs >= 3])) if (hs >= 3).any() else float(hs.max())
    out = [list(b) for b in bs]
    changed = True
    while changed and len(out) > 1:
        changed = False
        for i, (s, e) in enumerate(out):
            if e - s >= 0.4 * med:
                continue
            gu = s - out[i - 1][1] if i > 0 else 1e9
            gd = out[i + 1][0] - e if i + 1 < len(out) else 1e9
            g, j = (gu, i - 1) if gu <= gd else (gd, i + 1)
            if g < 0.6 * med:
                out[j] = [min(out[j][0], s), max(out[j][1], e)]
                del out[i]
                changed = True
                break
    return [tuple(b) for b in out]


def _dilate(v, r=1):
    out = v.copy()
    for k in range(1, r + 1):
        out[k:] |= v[:-k]
        out[:-k] |= v[k:]
    return out


def _edge_top(a, box, k=EDGE_K):
    """上边：(kind, n)。cut = 刀口里外同一（相邻）列都有墨；touch = 刀口就是图边且贴着墨。"""
    x0, y0, x1, y1 = box
    ins = (a[y0:min(y1, y0 + k), x0:x1] > T_INK).any(axis=0)
    if not ins.any():
        return None, 0
    if y0 <= 0:
        return "touch", int(ins.sum())
    out = (a[max(0, y0 - k):y0, x0:x1] > T_INK).any(axis=0)
    n = int((ins & _dilate(out, 1)).sum())
    return ("cut", n) if n >= 3 else (None, n)


def _views(a, box):
    """四条边各转成“上边”来看：返回 [(边名, 数组, box)]。"""
    H, W = a.shape
    x0, y0, x1, y1 = box
    return [("top", a, (x0, y0, x1, y1)),
            ("bottom", a[::-1, :], (x0, H - y1, x1, H - y0)),
            ("left", a.T, (y0, x0, y1, x1)),
            ("right", a.T[::-1, :], (y0, W - x1, y1, W - x0))]


def _fragment_top(a, box):
    """贴着上边的一条细墨带（别的行的字头、下伸笔画、碎点）：返回 (带高, 带里的墨点数, 参考行高) 或 None。"""
    x0, y0, x1, y1 = box
    cnt = row_counts(a, x0, x1, y0, y1)
    empty = max(1, int(round(0.003 * (x1 - x0))))
    bs = _runs(cnt > empty)
    if len(bs) < 2:
        return None
    hs = np.array([e - s for s, e in bs], float)
    ref = float(np.median(hs[1:])) if len(bs) > 2 else float(hs[1])
    s, e = bs[0]
    gap = bs[1][0] - e
    if (e - s) < 0.45 * ref and s < 0.6 * ref and gap > 0:
        return int(e - s), int(cnt[s:e].sum()), ref
    return None


def edge_issues(a, box, frag=True):
    """box 四条边的问题：[(边, 类, 说明)]。类 = cut / touch / fragment。"""
    out = []
    for name, v, b in _views(a, box):
        kind, n = _edge_top(v, b)
        if kind:
            out.append((name, kind, f"{n} px of ink across the edge" if kind == "cut" else f"{n} px of ink on the image border"))
            continue
        if frag and name in ("top", "bottom"):
            f = _fragment_top(v, b)
            if f:
                out.append((name, "fragment", f"thin band {f[0]} px high ({f[1]} ink px) next to the edge; line height ~{f[2]:.0f} px"))
    return out


# ---------------------------------------------------------------- 修
def _line_at(ls, y):
    for i, (s, e) in enumerate(ls):
        if s < y < e:
            return i
    return None


def _gap_cut(ls, i, side, pad, H):
    """第 i 行上方（side=-1）/ 下方（+1）的空隙里下刀：空隙不宽就取正中，宽了就离这一行 pad 像素。"""
    s, e = ls[i]
    if side < 0:
        prev = ls[i - 1][1] if i > 0 else 0
        g = s - prev
        return int(prev + g // 2) if g <= 2 * pad else int(s - pad)
    nxt = ls[i + 1][0] if i + 1 < len(ls) else H
    g = nxt - e
    return int(e + (g + 1) // 2) if g <= 2 * pad else int(e + pad)


def _overlap(a0, a1, b0, b1):
    return max(0, min(a1, b1) - max(a0, b0))


def _drop_bars(a, x0, y0, x1, y1, thr=0.5):
    """扫描页的装订线阴影、页边黑条（反相后是竖着的亮条）：框附近（上下各 12 % 图高）一半以上的行都有墨的列。
    这些列不算字：从 alpha 里抹掉（只在副本上）再分行；左右刀口落在亮条里 / 紧贴亮条时，挪到亮条靠字的那一侧外面。
    12-10 Wynne & Wormell 1963 p.1237（P3-S05）发现：左边的装订线阴影把整栏连成一条“行”，分行失败。"""
    H, W = a.shape
    lim = max(4, int(0.04 * W))
    wr0, wr1 = max(0, y0 - int(0.12 * H)), min(H, y1 + int(0.12 * H))
    c0, c1 = max(0, x0 - lim), min(W, x1 + lim)
    occ = (a[wr0:wr1, c0:c1] > T_INK).mean(axis=0)
    bar = occ > thr
    if not bar.any():
        return a, x0, x1
    runs = [(c0 + s_, c0 + e_) for s_, e_ in _runs(bar) if e_ - s_ >= 3]
    if not runs:
        return a, x0, x1
    a = a.copy()
    for s_, e_ in runs:
        a[wr0:wr1, s_:e_] = 0.0
        if s_ - 2 <= x0 < e_ + 2 and e_ < x1:            # 左刀口在亮条里 / 紧贴：挪到亮条右边外面
            x0 = e_ + 2
        if s_ - 2 < x1 <= e_ + 2 and s_ > x0:            # 右刀口同理
            x1 = s_ - 2
    return a, x0, x1


def fix_rows(a, box, req=None, pad=None):
    """上下边挪进行间空隙（按 x0–x1 这几列的墨迹分行）。req = (r0, r1) 必须完整的像素行（被引的行）：
    和 req 重叠超过半行的行算“要的”，整行留下；其余被刀口切到的行大半在框里就整行带上，否则整行去掉。"""
    H, W = a.shape
    x0, y0, x1, y1 = box
    a, x0, x1 = _drop_bars(a, x0, y0, x1, y1)
    ls = lines_of(a, x0, x1)
    if not ls:
        return box
    hs = [e - s for s, e in ls]
    med = float(np.median(hs))
    pad = int(round(0.45 * med)) if pad is None else int(pad)

    def keep(i, inside):
        s, e = ls[i]
        if req is not None and _overlap(s, e, req[0], req[1]) >= 0.5 * (e - s):
            return True
        if req is not None and _overlap(s, e, req[0], req[1]) > 0 and req[0] >= s and req[1] <= e:
            return True                                   # req 整个落在这一行里
        return inside >= 0.5 * (e - s)

    i = _line_at(ls, y0)
    if i is None:                                        # 刀口在空隙里：看贴着它的那一条是不是细碎带
        j = next((k for k, (s, e) in enumerate(ls) if s >= y0), None)
        if j is not None and (ls[j][1] - ls[j][0]) < 0.45 * med and (req is None or ls[j][1] <= req[0]):
            y0 = _gap_cut(ls, j, +1, pad, H)
    elif keep(i, ls[i][1] - y0):
        y0 = _gap_cut(ls, i, -1, pad, H)
    else:
        y0 = _gap_cut(ls, i, +1, pad, H)
    i = _line_at(ls, y1)
    if i is None:
        j = next((k for k in range(len(ls) - 1, -1, -1) if ls[k][1] <= y1), None)
        if j is not None and (ls[j][1] - ls[j][0]) < 0.45 * med and (req is None or ls[j][0] >= req[1]):
            y1 = _gap_cut(ls, j, -1, pad, H)
    elif keep(i, y1 - ls[i][0]):
        y1 = _gap_cut(ls, i, +1, pad, H)
    else:
        y1 = _gap_cut(ls, i, -1, pad, H)
    # 左右：刀口那一列有墨就往外挪到没墨的列（最多挪 4 % 图宽），挪不开就往里
    cols = (a[y0:y1, :] > T_INK).sum(axis=0)
    lim = max(4, int(0.04 * W))

    def free(c):
        return c <= 0 or c >= W or cols[c] == 0

    if not free(x0) or (x0 > 0 and cols[x0 - 1] > 0 and cols[x0] > 0):
        c = next((x0 - d for d in range(lim) if x0 - d >= 0 and free(x0 - d)), None)
        x0 = c if c is not None else next((x0 + d for d in range(lim) if free(x0 + d)), x0)
    if not free(x1 - 1) or (x1 < W and cols[x1] > 0 and cols[x1 - 1] > 0):
        c = next((x1 + d for d in range(lim) if x1 + d <= W and free(x1 + d - 1)), None)
        x1 = c if c is not None else next((x1 - d for d in range(lim) if free(x1 - d - 1)), x1)
    return (max(0, x0), max(0, y0), min(W, x1), min(H, y1))


def nudge_rows(a, box, reach=None):
    """fix_rows 之后上 / 下边仍有几个像素的笔画尖跨过刀口（行间空隙里有零星的上伸 / 下伸笔画尖，几行被判成一条行带）时，
    在 ±reach 像素（默认图高的 0.6 %）内把这条边挪到最近的、刀口不再切到笔画的那一行（第四章分支的 _nudge，12-10 并进来）。"""
    H, W = a.shape
    box = list(box)
    bad = {e for e, k, _ in edge_issues(a, tuple(box), frag=False) if k == "cut"} & {"top", "bottom"}
    if not bad:
        return tuple(box)
    cnt = row_counts(a, box[0], box[2])
    R = max(2, int(0.006 * H)) if reach is None else int(reach)
    for i, e in ((1, "top"), (3, "bottom")):
        if e not in bad:
            continue
        y = box[i]
        for yy in sorted(range(max(1, y - R), min(H - 1, y + R) + 1), key=lambda v: abs(v - y)):
            if cnt[yy] > 0 and cnt[yy - 1] > 0:
                continue
            trial = list(box)
            trial[i] = yy
            if trial[3] - trial[1] < 4:
                continue
            if not [k for k in edge_issues(a, tuple(trial), frag=False) if k[0] == e and k[1] == "cut"]:
                box[i] = yy
                break
    return tuple(box)


def trim_border_partial(a, box, frac=0.8):
    """预处理图的框贴着原图的上 / 下边（box 边 = 图边）时，贴边那一行若比中位行高矮一截（只剩半行），把这条边挪到它前面的行间空隙
    （原图本身就裁到半行时用；guard 只管框在图里面的刀口）。返回新框。"""
    H, W = a.shape
    x0, y0, x1, y1 = box
    ls = lines_of(a, x0, x1)
    if len(ls) < 3:
        return box
    med = float(np.median([e - s for s, e in ls]))
    if y1 >= H and ls[-1][1] >= H - 1 and (ls[-1][1] - ls[-1][0]) < frac * med:
        y1 = _gap_cut(ls, len(ls) - 1, -1, int(round(0.45 * med)), H)
    if y0 <= 0 and ls[0][0] <= 1 and (ls[0][1] - ls[0][0]) < frac * med:
        y0 = _gap_cut(ls, 0, +1, int(round(0.45 * med)), H)
    return (x0, y0, x1, y1)


def guard(a, box, req=None, pad=None):
    """box 四边都干净（不切笔画、不贴细碎带）就原样返回；否则 fix_rows（再 nudge_rows 兜底），修完再查一遍。返回 (box, 修前的问题)。"""
    iss = [i for i in edge_issues(a, box) if i[1] != "touch"]
    if not iss:
        return box, []
    nb = fix_rows(a, box, req=req, pad=pad)
    nb = nudge_rows(a, nb)
    # 保险：修完的框比被引的行矮一大截（分行失败）就不用它，只在原框上做小挪动
    if req is not None and (nb[3] - nb[1]) < 0.6 * (req[1] - req[0]):
        nb = nudge_rows(a, box)
        iss = iss + [("-", "fallback", f"fix_rows collapsed to {nb}; kept the original box (nudged)")]
    return nb, iss


def norm_guard(a, crop, req=None, pad=None):
    """归一化 (u0, v0, u1, v1) 版：返回 (新 crop, 修前的问题)。req = (v0, v1) 归一化。"""
    H, W = a.shape
    box = (round(crop[0] * W), round(crop[1] * H), round(crop[2] * W), round(crop[3] * H))
    rq = None if req is None else (int(req[0] * H), int(np.ceil(req[1] * H)))
    nb, iss = guard(a, box, req=rq, pad=pad)
    if not iss:
        return tuple(crop), []
    return (nb[0] / W, nb[1] / H, nb[2] / W, nb[3] / H), iss


# ---------------------------------------------------------------- 线图：扩到整张图完整，邻近的字和碎点抹掉
def fit_art(a, box, keep_in=0.6, big_in=0.3, min_big=150, margin=10, keep=(), drop=(), speck=(30, 12)):
    """a = 一块够大的窗口的 alpha（0–1），box = 原来的裁切框（窗口像素）。按连通域判断哪些墨属于这张图：
      面积 ≥ min_big 且至少 big_in 在原框里的（镜片轮廓、光轴、曲线）、或至少 keep_in 在原框里的（虚线段、小标注），
      再加上和 keep 矩形相交的；和 drop 矩形相交的、孤立小点（面积 < speck[0] 且离大块 > speck[1] 像素）不算。
    新框 = 这些连通域的外框 + margin（不超出窗口）。返回 (新框, 新框里“保留”的掩膜, 说明)。
    新框里不属于这张图的墨（被原框切到的邻行文字、图注、旁边那张图的线头、噪点）由调用者按掩膜抹掉。"""
    from scipy import ndimage
    H, W = a.shape
    m = a > T_INK
    lab, n = ndimage.label(m, structure=np.ones((3, 3)))
    if n == 0:
        return box, np.zeros((box[3] - box[1], box[2] - box[0]), bool), {"kept": 0}
    idx = np.arange(1, n + 1)
    area = ndimage.sum(m, lab, idx)
    x0, y0, x1, y1 = box
    ins = ndimage.sum(m[y0:y1, x0:x1], lab[y0:y1, x0:x1], idx) / np.maximum(area, 1)
    sl = ndimage.find_objects(lab)

    def hits(k, rects):                       # 连通域有像素落在矩形里（不是外框相交）
        for r in rects:
            r0, r1 = max(0, int(r[1])), min(H, int(r[3]))
            c0, c1 = max(0, int(r[0])), min(W, int(r[2]))
            if r1 > r0 and c1 > c0 and (lab[r0:r1, c0:c1] == k + 1).any():
                return True
        return False

    kept = [k for k in range(n) if ((area[k] >= min_big and ins[k] >= big_in) or ins[k] >= keep_in or hits(k, keep))
            and not hits(k, drop)]
    big = [k for k in kept if area[k] >= min_big]
    if big:
        dist = ndimage.distance_transform_edt(~np.isin(lab, np.array(big) + 1))
        kept = [k for k in kept if area[k] >= speck[0] or dist[sl[k]][lab[sl[k]] == k + 1].min() <= speck[1]]
    if not kept:
        return box, np.zeros((y1 - y0, x1 - x0), bool), {"kept": 0}
    ys0 = min(sl[k][0].start for k in kept); ys1 = max(sl[k][0].stop for k in kept)
    xs0 = min(sl[k][1].start for k in kept); xs1 = max(sl[k][1].stop for k in kept)
    nb = (max(0, xs0 - margin), max(0, ys0 - margin), min(W, xs1 + margin), min(H, ys1 + margin))
    keepm = np.isin(lab, np.array(kept) + 1)[nb[1]:nb[3], nb[0]:nb[2]]
    clipped = [s for s, c in (("left", xs0 - margin < 0), ("top", ys0 - margin < 0), ("right", xs1 + margin > W), ("bottom", ys1 + margin > H)) if c]
    erased = int((m[nb[1]:nb[3], nb[0]:nb[2]] & ~keepm).sum())
    return nb, keepm, {"kept": len(kept), "erased_px": erased, "window_clipped": clipped}


def apply_mask(rgba, keepm, grow=2):
    """把 RGBA（PIL）里不在 keepm（膨胀 grow 像素，留住抗锯齿的边）里的墨抹成全透明。"""
    from PIL import Image
    from scipy import ndimage
    arr = np.asarray(rgba).copy()
    k = ndimage.binary_dilation(keepm, iterations=grow) if grow else keepm
    arr[..., 3][~k[:arr.shape[0], :arr.shape[1]]] = 0
    return Image.fromarray(arr, "RGBA")


# ---------------------------------------------------------------- 孤立小点
def specks(a, max_area=40, min_dist=12, big=400):
    """孤立的小墨点：连通域面积 ≤ max_area，离最近的“大”连通域（面积 ≥ big）超过 min_dist 像素。返回 [(y0, x0, y1, x1, 面积)]。"""
    from scipy import ndimage
    m = a > T_INK
    lab, n = ndimage.label(m, structure=np.ones((3, 3)))
    if n == 0:
        return []
    area = ndimage.sum(m, lab, index=np.arange(1, n + 1))
    bigmask = np.isin(lab, np.where(area >= big)[0] + 1)
    if not bigmask.any():
        return []
    dist = ndimage.distance_transform_edt(~bigmask)
    sl = ndimage.find_objects(lab)
    out = []
    for k, s in enumerate(sl):
        if area[k] > max_area:
            continue
        d = dist[s][lab[s] == k + 1].min()
        if d > min_dist:
            out.append((s[0].start, s[1].start, s[0].stop, s[1].stop, int(area[k])))
    return out


# ---------------------------------------------------------------- 场景里用
class Guard:
    """场景文件里用（12-09 4K 切字）：
        GUARD = crop_guard.Guard(_pil)              # _pil(name) → PIL 图
        region() 末尾  return GUARD(name, crop, req=(v0, v1))      req = 要整行保留的那几行（归一化 v）
        pic() 里      crop = GUARD(name, crop)                    手写的裁切框：被刀口切到的行大半在框里就整行带上，否则去掉
    框干净就原样返回（已经出过 4K 的镜头画面不变）；region() 修过的框再进 pic() 不会再动。
    环境变量 CROP_TRACE=1 时每修一处打印一行。"""

    def __init__(self, loader):
        self.loader = loader
        self.a = {}
        self.done = set()
        self.log = []

    def ink(self, name):
        if name not in self.a:
            self.a[name] = ink_of(self.loader(name))
        return self.a[name]

    @staticmethod
    def _key(name, crop):
        return (name, tuple(round(float(v), 9) for v in crop))

    def __call__(self, name, crop, req=None):
        crop = tuple(float(v) for v in crop)
        import os
        if os.environ.get("CROP_GUARD_OFF"):         # 排查脚本取“修前”的框用
            return crop
        if self._key(name, crop) in self.done:
            return crop
        a = self.ink(name)
        if a is None:
            return crop
        new, iss = norm_guard(a, crop, req)
        new = tuple(float(v) for v in new)
        self.done.add(self._key(name, new))
        if iss:
            self.log.append((name, crop, new, iss))
            import os
            if os.environ.get("CROP_TRACE"):
                print(f"CROP {name} {tuple(round(v, 4) for v in crop)} -> {tuple(round(v, 4) for v in new)} {iss}")
        return new
