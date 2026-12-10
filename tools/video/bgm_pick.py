# -*- coding: utf-8 -*-
r"""预告片配乐挑段：先给一批曲子提特征，再拿一条“想要的响度起伏”在每首曲子上滑窗打分，列出最合适的入点（也试同一首拼两段）。

来历：《光学设计方法史》预告片（2026-12-10）`trailer\bgm_try\_scripts\bgm_analyze.py` + `bgm_score.py`。作者把《奥德赛》23 首、
《奥本海默》24 首原声下到项目里，这两个脚本扫完 47 首、挑出 5 个候选各出一版试配（bgm_mix.py），作者选了 Theorists。
原脚本写死了项目路径和那支 88.4 s 预告的节拍结构；这里路径改参数，节拍结构改成 --spec 的 JSON（不给就用那一支的，`spec` 子命令打印出来照着改）。
打分只是把几十首曲子筛到五六个候选，最后靠听：那一期得分最高的 Los Alamos（2.92）没被选上，作者选的 Theorists 得分 2.45，
在五个候选里推荐排第五。

  features：对 <音乐目录> 下每个音频（PyAV 只读）在 0.25 s 步长、0.5 s 块上算：
    kdb    K 计权 RMS（BS.1770 预滤波，L+R 功率和，−0.691）= 0.5 s 瞬时响度，近似 LUFS
    rdb    单声道下混的普通 RMS dB
    onm    块内平均谱通量（对数幅度、半波整流、30 Hz–8 kHz）= 起音 / 节奏密度
    onx    块内最大谱通量（重音强度）
    chroma 12 个音级的能量（55 Hz–5 kHz），每块 L2 归一
    写 <缓存目录>\<序号>.npz + index.json。
  score：每首曲子上滑一个和预告一样长的窗（0.25 s 一步），按 spec 打分：
    总分 = 1.0·C + 0.9·L + 0.7·R + 0.6·Q + 0.3·P（满分约 3.5，权重在 spec.weights）
      C  1 s 平滑后的 K 计权响度和目标曲线的皮尔逊相关（spec.corr 区间；冷开头反正要淡入，不算）
      L  落点（片名那一刀）：进 hit 区间时的响度跳变、acc 区间的起音重音 z 分、close 区间离窗内最响有多近
      R  推进：from → to 的上升、strong 段比 quiet 段响多少、drive 段起音密度上升、strong 段接近窗内顶部
      Q  安静段（旁白底下）：比响段低 10 dB、平稳（标准差小）、起音比 drive 段少
      P  第一次高点：peak 段比 pre 段和 dip 段都响（先高再落）
    拼接：同一首曲子两段在 spec.seams 的某个时刻接上，同样打分再扣 0.25、扣接缝两边的电平跳变和色度（和弦）不像的分。
  音乐可以晚进 pre_s 秒、早停 post_s 秒；spec.need 区间里必须真有音乐。

用法（任何装了 numpy、scipy、PyAV 的 Python；只读音乐文件）：
  python -I bgm_pick.py features <音乐目录> <缓存目录> [--pattern "*.flac"] [--jobs 12]
  python -I bgm_pick.py spec > my_spec.json          （打印那一期的 spec，照着改时刻）
  python -I bgm_pick.py score <缓存目录> [--spec my_spec.json] [--out scores.json]
"""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_util import kweight  # noqa: E402

# ============================================================== features（原 bgm_analyze.py）
SR = 22050
HOP_S = 0.25
BLK_S = 0.5
NFFT = 2048
SHOP = 512


def decode(path, sr=SR, layout="stereo"):
    import av
    out = []
    with av.open(str(path)) as c:
        st = c.streams.audio[0]
        src_sr = st.rate
        rs = av.AudioResampler(format="fltp", layout=layout, rate=sr)
        for fr in c.decode(st):
            for o in rs.resample(fr):
                out.append(o.to_ndarray())
        for o in rs.resample(None):
            out.append(o.to_ndarray())
    x = np.concatenate(out, axis=1).astype(np.float32)
    return x, src_sr


def grid_blocks(n_samples, sr):
    hop = int(round(HOP_S * sr))
    blk = int(round(BLK_S * sr))
    nk = max(0, (n_samples - blk) // hop + 1)
    starts = np.arange(nk) * hop
    return starts, blk


def features(path):
    x, src_sr = decode(path)
    n = x.shape[1]
    dur = n / SR
    starts, blk = grid_blocks(n, SR)
    # K-weighted power, L+R
    k = kweight(x.astype(np.float64), SR)
    p = (k ** 2).sum(axis=0)
    cs = np.concatenate([[0.0], np.cumsum(p)])
    ms = (cs[starts + blk] - cs[starts]) / blk
    kdb = -0.691 + 10 * np.log10(ms + 1e-12)
    m = x.mean(axis=0).astype(np.float64)
    cs2 = np.concatenate([[0.0], np.cumsum(m ** 2)])
    rdb = 10 * np.log10((cs2[starts + blk] - cs2[starts]) / blk + 1e-12)
    # STFT in chunks
    win = np.hanning(NFFT).astype(np.float32)
    nfr = 1 + (n - NFFT) // SHOP
    freqs = np.fft.rfftfreq(NFFT, 1 / SR)
    band = (freqs >= 30) & (freqs <= 8000)
    cmask = (freqs >= 55) & (freqs <= 5000)
    pc = (np.round(12 * np.log2(np.maximum(freqs[cmask], 1) / 440.0) + 69).astype(int)) % 12
    P = np.zeros((12, cmask.sum()), np.float32)
    P[pc, np.arange(cmask.sum())] = 1
    m32 = m.astype(np.float32)
    flux = np.zeros(nfr, np.float32)
    chroma = np.zeros((nfr, 12), np.float32)
    prev = None
    CH = 4096
    for f0 in range(0, nfr, CH):
        f1 = min(nfr, f0 + CH)
        idx = (np.arange(f0, f1) * SHOP)[:, None] + np.arange(NFFT)[None, :]
        S = np.abs(np.fft.rfft(m32[idx] * win, axis=1)).astype(np.float32)
        L = np.log1p(S[:, band] * 10.0)
        if prev is None:
            d = np.diff(L, axis=0, prepend=L[:1])
        else:
            d = np.diff(np.vstack([prev, L]), axis=0)
        flux[f0:f1] = np.maximum(d, 0).sum(axis=1)
        prev = L[-1:]
        chroma[f0:f1] = (S[:, cmask] ** 2) @ P.T
    fc = (np.arange(nfr) * SHOP + NFFT / 2) / SR  # frame centre time
    # aggregate frames into grid blocks [start, start+0.5)
    t0 = starts / SR
    t1 = t0 + BLK_S
    i0 = np.searchsorted(fc, t0)
    i1 = np.searchsorted(fc, t1)
    csf = np.concatenate([[0.0], np.cumsum(flux.astype(np.float64))])
    cnt = np.maximum(i1 - i0, 1)
    onm = (csf[i1] - csf[i0]) / cnt
    onx = np.array([flux[a:b].max() if b > a else 0.0 for a, b in zip(i0, i1)])
    csc = np.vstack([np.zeros((1, 12)), np.cumsum(chroma.astype(np.float64), axis=0)])
    ch = (csc[i1] - csc[i0]) / cnt[:, None]
    ch = ch / (np.linalg.norm(ch, axis=1, keepdims=True) + 1e-12)
    return dict(kdb=kdb.astype(np.float32), rdb=rdb.astype(np.float32),
                onm=onm.astype(np.float32), onx=onx.astype(np.float32),
                chroma=ch.astype(np.float32), dur=dur, src_sr=src_sr)


def _work(args):
    i, path, cache = args
    out = Path(cache) / f"{i:02d}.npz"
    if out.exists():
        d = np.load(out)
        return i, path, float(d["dur"]), int(d["src_sr"])
    f = features(path)
    np.savez_compressed(out, **f)
    return i, path, f["dur"], f["src_sr"]


def cmd_features(music_dir, cache, pattern="*.flac", jobs=12):
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    files = sorted(Path(music_dir).glob(pattern), key=lambda p: p.name)
    if not files:
        raise SystemExit(f"no {pattern} in {music_dir}")
    from multiprocessing import Pool
    with Pool(min(jobs, os.cpu_count() or 4)) as pool:
        res = pool.map(_work, [(i, p, str(cache)) for i, p in enumerate(files)])
    idx = []
    for i, path, dur, ssr in sorted(res):
        idx.append(dict(idx=i, file=path.name, path=str(path), dur=round(dur, 3), src_sr=ssr))
        print(f"{i:02d} {dur:7.1f}s {ssr} {path.name}")
    (cache / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


# ============================================================== score（原 bgm_score.py）
# 那一期 88.4 s 预告的节拍结构（时间线秒）：0–5 冷开头（实拍，静音）→ 5–24 手算两镜（旁白）→ 24 机器蒙太奇 → 36–44 机器开始自己改镜头
# → 44–61.6 两句引语（旁白）→ 61.6 逃逸函数 → 68.7–73.8 方程露出（第一个高点）→ 73.8–82.4 “至今没有交出去的事”（回落）→ 82.4 片名（落点）
DEFAULT_SPEC = {
    "length": 88.4,
    "target": [[0, -18], [5, -14], [24, -13], [24.2, -11], [36, -3], [36.3, -1.5], [44, -1],
               [44.3, -6], [61.5, -5.5], [61.7, -5.5], [68, -3], [70, 0], [73.6, 0],
               [74.2, -8], [82.0, -8.5], [82.4, 0.5], [84, 0], [86.5, -4], [88.4, -9]],
    "corr": [5, 88.4],
    "quiet": [5, 24],
    "rise": {"from": [24, 25.5], "to": [34.5, 36.1], "strong": [36.2, 44], "drive": [24.2, 44]},
    "loud_from": 24.2,
    "landing": {"pre": [79, 81.9], "hit": [82.0, 83.5], "acc": [82.0, 83.0], "acc_base": [76, 81.8], "close": [82.0, 84.0]},
    "peak": {"peak": [68, 73.5], "pre": [61.5, 66], "dip": [75, 81.5]},
    "need": [5.0, 83.5],
    "seams": [24.133, 61.567],
    "early_seam_before": 30,
    "weights": {"C": 1.0, "L": 0.9, "R": 0.7, "Q": 0.6, "P": 0.3},
    "pre_s": 5.0,
    "post_s": 5.0,
}
H = 0.25


def setup(spec):
    """把 spec 摊成原 bgm_score.py 的那些模块常量。"""
    global SPEC, TL, N, TC, PRE, POST, SEAMS, TGT, EARLY, NEED, W
    global M_CORR, M_Q, M_R1a, M_R1b, M_STRONG, M_DRIVE, M_LOUD
    global M_L_PRE, M_L_HIT, M_L_ACC, M_L_ACCB, M_L_CL, M_P_PK, M_P_PRE, M_P_DIP
    SPEC = spec
    TL = spec["length"]
    N = int(round((TL - 0.5) / H)) + 1        # 0.5 s blocks on the timeline
    TC = np.arange(N) * H + 0.25              # block centres on the timeline
    PRE = int(round(spec["pre_s"] / H))       # allow music to start up to pre_s late
    POST = int(round(spec["post_s"] / H))     # allow the track to end up to post_s early
    SEAMS = list(spec["seams"])
    EARLY = spec["early_seam_before"]
    NEED = spec["need"]
    W = spec["weights"]
    pts = spec["target"]
    TGT = np.interp(TC, [p[0] for p in pts], [p[1] for p in pts])
    M_CORR = seg(*spec["corr"])
    M_Q = seg(*spec["quiet"])
    r = spec["rise"]
    M_R1a, M_R1b = seg(*r["from"]), seg(*r["to"])
    M_STRONG = seg(*r["strong"])
    M_DRIVE = seg(*r["drive"])
    M_LOUD = seg(spec["loud_from"], TL)
    la = spec["landing"]
    M_L_PRE, M_L_HIT, M_L_ACC = seg(*la["pre"]), seg(*la["hit"]), seg(*la["acc"])
    M_L_ACCB, M_L_CL = seg(*la["acc_base"]), seg(*la["close"])
    pk = spec["peak"]
    M_P_PK, M_P_PRE, M_P_DIP = seg(*pk["peak"]), seg(*pk["pre"]), seg(*pk["dip"])


def seg(a, b):
    return (TC >= a) & (TC < b)


def load(cache, i):
    d = np.load(Path(cache) / f"{i:02d}.npz")
    k = d["kdb"].astype(np.float64)
    p95 = np.percentile(k, 95)
    x = np.maximum(k, p95 - 40)
    on = d["onm"].astype(np.float64)
    on = on / (np.percentile(on, 95) + 1e-9)
    ox = d["onx"].astype(np.float64)
    ox = ox / (np.percentile(ox, 95) + 1e-9)
    fl = p95 - 40
    xp = np.concatenate([np.full(PRE, fl), x, np.full(POST, fl)])
    xs = np.convolve(xp, np.ones(4) / 4, mode="same")
    onp = np.concatenate([np.zeros(PRE), on, np.zeros(POST)])
    oxp = np.concatenate([np.zeros(PRE), ox, np.zeros(POST)])
    chp = np.concatenate([np.zeros((PRE, 12)), d["chroma"], np.zeros((POST, 12))])
    real = np.concatenate([np.zeros(PRE, bool), np.ones(len(k), bool), np.zeros(POST, bool)])
    return dict(x=xp, xs=xs, on=onp, ox=oxp, ch=chp, real=real, dur=float(d["dur"]))


def mmean(Wn, m):
    return Wn[:, m].mean(axis=1)


def components(X, XS, ON, OX):
    """X, XS, ON, OX: (nw, N) windows. Returns dict of component arrays."""
    # C
    a = XS[:, M_CORR]
    a = a - a.mean(axis=1, keepdims=True)
    t = TGT[M_CORR] - TGT[M_CORR].mean()
    C = (a @ t) / (np.linalg.norm(a, axis=1) * np.linalg.norm(t) + 1e-9)
    # reference loud level of the window (mean of top 25 % blocks after loud_from)
    loud = X[:, M_LOUD]
    ref = np.sort(loud, axis=1)[:, -loud.shape[1] // 4:].mean(axis=1)
    p95 = np.percentile(X[:, M_CORR], 95, axis=1)
    # Q
    q_lvl = mmean(X, M_Q)
    q1 = np.clip((ref - q_lvl) / 10, 0, 1)
    q2 = np.clip(1 - (XS[:, M_Q].std(axis=1) - 2) / 4, 0, 1)
    q3 = np.clip((mmean(ON, M_DRIVE) - mmean(ON, M_Q)) / 0.3, 0, 1)
    Q = 0.5 * q1 + 0.25 * q2 + 0.25 * q3
    # R
    rise = mmean(XS, M_R1b) - mmean(XS, M_R1a)
    r1 = np.clip(rise / 8, -1, 1)
    strong = mmean(X, M_STRONG) - q_lvl
    r2 = np.clip(strong / 10, -1, 1)
    r3 = np.clip((mmean(ON, M_DRIVE) - mmean(ON, M_Q)) / 0.3, -1, 1)
    r4 = np.clip(1 - (p95 - mmean(X, M_STRONG) - 2) / 6, 0, 1)
    R = 0.3 * r1 + 0.3 * r2 + 0.2 * r3 + 0.2 * r4
    # L
    jump = X[:, M_L_HIT].max(axis=1) - mmean(X, M_L_PRE)
    l1 = np.clip(jump / 6, 0, 1)
    base = OX[:, M_L_ACCB]
    accz = (OX[:, M_L_ACC].max(axis=1) - base.mean(axis=1)) / (base.std(axis=1) + 0.05)
    l2 = np.clip(accz / 3, 0, 1)
    l3 = np.clip(1 - (p95 - X[:, M_L_CL].max(axis=1)) / 6, 0, 1)
    L = 0.35 * l1 + 0.35 * l2 + 0.3 * l3
    # P
    pk = mmean(X, M_P_PK)
    P = 0.5 * np.clip((pk - mmean(X, M_P_PRE)) / 6, -1, 1) + 0.5 * np.clip((pk - mmean(X, M_P_DIP)) / 6, -1, 1)
    total = W["C"] * C + W["L"] * L + W["R"] * R + W["Q"] * Q + W["P"] * P
    return dict(total=total, C=C, L=L, R=R, Q=Q, P=P, jump=jump, accz=accz, rise=rise,
                strong=strong, quiet=ref - q_lvl)


def windows(f):
    from numpy.lib.stride_tricks import sliding_window_view as swv
    X = swv(f["x"], N)
    XS = swv(f["xs"], N)
    ON = swv(f["on"], N)
    OX = swv(f["ox"], N)
    nw = X.shape[0]
    j = np.arange(nw)
    start = (j - PRE) * H
    # audio must be real over spec.need
    ok = (start + NEED[0] >= -1e-9) & (start + NEED[1] <= f["dur"] + 1e-9)
    return X, XS, ON, OX, start, ok


def nms(scores, starts, k, sep):
    order = np.argsort(-scores)
    pick = []
    for o in order:
        if not np.isfinite(scores[o]):
            break
        if all(abs(starts[o] - starts[p]) >= sep for p in pick):
            pick.append(o)
        if len(pick) >= k:
            break
    return pick


def splice_search(f, X, XS, ON, OX, start, ok, seam, K=60):
    mc = int(np.searchsorted(TC, seam))
    # front validity: real audio need[0] .. seam+0.5 ; back validity: seam-0.5 .. need[1]
    st = start
    okf = (st + NEED[0] >= 0) & (st + seam + 0.5 <= f["dur"])
    okb = (st + seam - 0.5 >= 0) & (st + NEED[1] <= f["dur"])
    comp = components(X, XS, ON, OX)
    # partial proxies
    tf = TGT[:mc][M_CORR[:mc]]
    tb = TGT[mc:]

    def pcorr(Wn, t):
        a = Wn - Wn.mean(axis=1, keepdims=True)
        tt = t - t.mean()
        return (a @ tt) / (np.linalg.norm(a, axis=1) * np.linalg.norm(tt) + 1e-9)
    cf = pcorr(XS[:, :mc][:, M_CORR[:mc]], tf)
    cb = pcorr(XS[:, mc:], tb)
    if seam < EARLY:
        sf = cf + 0.6 * comp["Q"]
        sb = cb + 0.9 * comp["L"] + 0.3 * comp["P"] + 0.4 * np.clip(comp["rise"] / 8, -1, 1)
    else:
        sf = cf + 0.6 * comp["Q"] + 0.7 * comp["R"]
        sb = cb + 0.9 * comp["L"] + 0.3 * comp["P"]
    sf = np.where(okf, sf, -np.inf)
    sb = np.where(okb, sb, -np.inf)
    fi = nms(sf, start, K, 3.0)
    bi = nms(sb, start, K, 3.0)
    if not fi or not bi:
        return []
    F = np.array(fi)[:, None].repeat(len(bi), 1).ravel()
    B = np.array(bi)[None, :].repeat(len(fi), 0).ravel()
    keep = np.abs(start[F] - start[B]) >= 10.0
    F, B = F[keep], B[keep]
    if len(F) == 0:
        return []

    def cat(Wn):
        return np.concatenate([Wn[F, :mc], Wn[B, mc:]], axis=1)
    comp2 = components(cat(X), cat(XS), cat(ON), cat(OX))
    # seam penalties
    xf = X[F, mc - 4:mc].mean(axis=1)
    xb = X[B, mc:mc + 4].mean(axis=1)
    d = xb - xf
    if seam < EARLY:
        lvl_pen = 0.05 * np.clip(-d - 2, 0, None) + 0.03 * np.clip(d - 10, 0, None)
    else:
        lvl_pen = 0.05 * np.clip(np.abs(d) - 4, 0, None)
    ch = f["ch"]
    cfv = np.stack([ch[F + mc - 8 + q] for q in range(8)]).mean(axis=0)
    cbv = np.stack([ch[B + mc + q] for q in range(8)]).mean(axis=0)
    cos = (cfv * cbv).sum(axis=1) / (np.linalg.norm(cfv, axis=1) * np.linalg.norm(cbv, axis=1) + 1e-9)
    ch_pen = 0.4 * (1 - cos)
    tot = comp2["total"] - 0.25 - lvl_pen - ch_pen
    out = []
    for o in np.argsort(-tot)[:3]:
        out.append(dict(seam=seam, front_start=float(start[F[o]]), back_start=float(start[B[o]]),
                        total=float(tot[o]), raw=float(comp2["total"][o]), lvl_jump=float(d[o]),
                        chroma_cos=float(cos[o]),
                        **{k: float(comp2[k][o]) for k in ["C", "L", "R", "Q", "P", "jump", "accz", "rise", "strong", "quiet"]}))
    return out


def mmss(t):
    s = "-" if t < 0 else ""
    t = abs(t)
    return f"{s}{int(t // 60)}:{t % 60:05.2f}"


def cmd_score(cache, out=None):
    idx = json.loads((Path(cache) / "index.json").read_text(encoding="utf-8"))
    res = []
    for e in idx:
        f = load(cache, e["idx"])
        X, XS, ON, OX, start, ok = windows(f)
        comp = components(X, XS, ON, OX)
        tot = np.where(ok, comp["total"], -np.inf)
        picks = nms(tot, start, 3, 12.0)
        wins = [dict(start=float(start[p]), **{k: float(comp[k][p]) for k in comp}) for p in picks]
        spl = []
        for s in SEAMS:
            spl += splice_search(f, X, XS, ON, OX, start, ok, s)
        spl.sort(key=lambda d: -d["total"])
        res.append(dict(**e, windows=wins, splices=spl[:4]))
    out = Path(out) if out else Path(cache) / "scores.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    rows = []
    for r in res:
        for w in r["windows"]:
            rows.append((w["total"], r["idx"], r["file"][:44], mmss(w["start"]), w))
    rows.sort(key=lambda z: -z[0])
    print("== whole windows (top 40) ==   start = track time at timeline 0")
    print(" tot    C     L     R     Q     P   jump accz rise strong quiet | idx start   track")
    for tot, i, name, st, w in rows[:40]:
        print(f"{tot:5.2f} {w['C']:5.2f} {w['L']:5.2f} {w['R']:5.2f} {w['Q']:5.2f} {w['P']:5.2f} {w['jump']:5.1f} {w['accz']:4.1f} {w['rise']:5.1f} {w['strong']:5.1f} {w['quiet']:5.1f} | {i:02d} {st:>9s} {name}")
    srows = []
    for r in res:
        for s in r["splices"]:
            srows.append((s["total"], r["idx"], r["file"][:40], s))
    srows.sort(key=lambda z: -z[0])
    print("== splices (top 25) ==")
    for tot, i, name, s in srows[:25]:
        print(f"{tot:5.2f} raw {s['raw']:5.2f} C {s['C']:5.2f} L {s['L']:4.2f} R {s['R']:4.2f} Q {s['Q']:4.2f} seam {s['seam']:6.3f} "
              f"F {mmss(s['front_start']):>9s} B {mmss(s['back_start']):>9s} dlv {s['lvl_jump']:5.1f} chr {s['chroma_cos']:4.2f} | {i:02d} {name}")
    print(f"-> {out}")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # GBK console: file names like Göransson must not crash the print
    ap = argparse.ArgumentParser(description="BGM features + window scoring against a trailer loudness arc")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("features")
    p.add_argument("music_dir")
    p.add_argument("cache")
    p.add_argument("--pattern", default="*.flac")
    p.add_argument("--jobs", type=int, default=12)
    sub.add_parser("spec")
    p = sub.add_parser("score")
    p.add_argument("cache")
    p.add_argument("--spec")
    p.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "features":
        cmd_features(a.music_dir, a.cache, a.pattern, a.jobs)
    elif a.cmd == "spec":
        print(json.dumps(DEFAULT_SPEC, ensure_ascii=False, indent=1))
    else:
        spec = dict(DEFAULT_SPEC)
        if a.spec:
            spec.update(json.loads(Path(a.spec).read_text(encoding="utf-8")))
        setup(spec)
        cmd_score(a.cache, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
