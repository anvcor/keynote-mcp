# -*- coding: utf-8 -*-
r"""一首配乐的拍点、速度、小节、重音和织体变化（卡点剪辑用）。

来历：《光学设计方法史》预告片卡点版（2026-12-10）`trailer\bgm_try\_scripts\beat_theorists.py`。原脚本写死了 Theorists 那一首和分析区间；
这里曲子、区间、拍长搜索范围都是参数。那一期测出来：99.98 BPM（就是 100 BPM 的点击轨，每拍 0.600 s = 60 fps 下 36 帧），
拍间隔标准差 17 ms，直线拟合残差 11 ms；4 拍一小节、两小节换一次和弦，乐句 4 小节；后段最强的重音拿来卡片名。

算的是什么（曲内秒）：
  onset envelope : 对数幅度谱通量，100 Hz 帧率（48 kHz 下 hop 480），全频带和低频带（< 250 Hz）两条
  period         : 拍长 P = 使 lag k·P（k = 1..40）处起音自相关之和最大的那个，在 --period 范围内按 0.1 ms 搜
  beats          : 动态规划拍点跟踪（Ellis 2007）用这个拍长，每拍再吸附到 ±40 ms 内的起音最大处
  local tempo    : 拍间隔（每 16 拍一段看有没有渐快渐慢）
  bars           : 拍子（2/3/4/6/8）和相位由“拍同步色度变化 + 低频起音 + 响度上升”定（和弦换、低音落在小节线上）；
                   起音曲线每拍都差不多强时（持续的三连音型），单靠它分不出强拍，要看低音换和弦。
                   meter_contrast 只作参考：Theorists 上它最高的是 6，实际是 4 拍一小节——chroma_change_acf 在 8、16 拍处是峰
                   （每 8 拍换一次和弦），那一期按低音换和弦的相位定了小节线，再听一遍确认
  accents       : 起音强度比前后 ±7 拍的中位数高的 z 分（≥ 2.5 算重音）
  texture changes: 拍同步的对数频带能量 + 色度做棋盘核新颖度（核 8 拍），峰值高于均值 + 1.5σ

用法（numpy、scipy、PyAV；只读音乐文件）：
  python -I beatmap.py <曲子.flac> --start 82 --end 194.4 [--period 0.55,0.65] [--out beats.json]
输出 json：period_s、bpm、beats（秒）、accent_z、meter_phase_scores、meter_contrast、chroma_change_acf、changes_t；
同名 _curves.npz（起音包络、响度曲线，画拍点图用）。拿到拍点后：拍点按序号做直线拟合当拍网格，剪点卡在网格上（那一期 ≤ 13 ms）。
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_util as M  # noqa: E402

FR = 100.0                    # onset frames per second


def stft_feats(m, sr=M.SR, hop=480, nfft=2048):
    n = 1 + (len(m) - nfft) // hop
    win = np.hanning(nfft).astype(np.float32)
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    # 24 log-spaced bands 40 Hz - 12 kHz
    edges = np.geomspace(40, 12000, 25)
    bidx = np.digitize(freqs, edges) - 1
    cm = (freqs >= 55) & (freqs <= 5000)
    pc = (np.round(12 * np.log2(np.maximum(freqs[cm], 1) / 440.0) + 69).astype(int)) % 12
    Pm = np.zeros((12, cm.sum()), np.float32)
    Pm[pc, np.arange(cm.sum())] = 1
    low = freqs < 250
    flux = np.zeros(n, np.float32)
    flux_lo = np.zeros(n, np.float32)
    bands = np.zeros((n, 24), np.float32)
    chroma = np.zeros((n, 12), np.float32)
    prev = None
    CH = 4000
    for f0 in range(0, n, CH):
        f1 = min(n, f0 + CH)
        idx = (np.arange(f0, f1) * hop)[:, None] + np.arange(nfft)[None, :]
        S = np.abs(np.fft.rfft(m[idx] * win, axis=1)).astype(np.float32)
        L = np.log1p(10 * S)
        D = np.diff(np.vstack([prev if prev is not None else L[:1], L]), axis=0)
        D = np.maximum(D, 0)
        flux[f0:f1] = D[:, (freqs > 30) & (freqs < 12000)].sum(axis=1)
        flux_lo[f0:f1] = D[:, low].sum(axis=1)
        P2 = S ** 2
        for k in range(24):
            sel = bidx == k
            if sel.any():
                bands[f0:f1, k] = P2[:, sel].sum(axis=1)
        chroma[f0:f1] = P2[:, cm] @ Pm.T
        prev = L[-1:]
    t = (np.arange(n) * hop + nfft / 2) / sr
    return t, flux, flux_lo, bands, chroma


def detrend(x, w):
    k = np.ones(w) / w
    return np.maximum(x - np.convolve(x, k, "same"), 0)


def acf(x):
    x = x - x.mean()
    r = np.correlate(x, x, "full")[len(x) - 1:]
    return r / r[0]


def best_period(env, lo=0.55, hi=0.65, kmax=40):
    r = acf(env)
    lags = np.arange(len(r)) / FR
    best = None
    for P in np.arange(lo, hi, 0.0001):
        ks = np.arange(1, kmax + 1) * P
        s = np.interp(ks, lags, r).sum()
        if best is None or s > best[0]:
            best = (s, P)
    return best[1]


def dp_beats(env, P, tight=300.0):
    per = P * FR
    n = len(env)
    score = env / (env.std() + 1e-9)
    cum = score.copy()
    back = -np.ones(n, int)
    lo, hi = int(round(per * 0.5)), int(round(per * 2.0))
    for i in range(hi, n):
        prev = np.arange(i - hi, i - lo + 1)
        pen = -tight * (np.log((i - prev) / per)) ** 2
        c = cum[prev] + pen
        j = int(np.argmax(c))
        cum[i] = score[i] + c[j]
        back[i] = prev[j]
    # start from the best of the last period
    i = int(np.argmax(cum[n - hi:])) + n - hi
    beats = [i]
    while back[i] >= 0:
        i = back[i]
        beats.append(i)
    return np.array(beats[::-1])


def analyse(track_path, A, B, plo, phi):
    tr = M.decode(track_path).astype(np.float64)
    m = tr.mean(axis=0).astype(np.float32)
    seg = m[int(A * M.SR):int(B * M.SR)]
    t, flux, flux_lo, bands, chroma = stft_feats(seg)
    t = t + A
    env = detrend(flux, 100)
    env_lo = detrend(flux_lo, 100)
    P = best_period(env, plo, phi)
    bi = dp_beats(env, P)
    # snap to local max +-40 ms
    bi = np.array([b - 4 + int(np.argmax(env[max(b - 4, 0):b + 5])) for b in bi])
    bt = t[bi]
    ibi = np.diff(bt)
    # loudness (K-weighted 0.4 s) at 100 Hz for plotting
    kt, kl = M.momentary(tr[:, int(A * M.SR):int(B * M.SR)], 0.4, 0.05)
    kt = kt + A
    # beat-synchronous features (interval from beat k to k+1)
    nb = len(bi) - 1
    bch = np.array([chroma[bi[k]:bi[k + 1]].mean(axis=0) for k in range(nb)])
    bch = bch / (np.linalg.norm(bch, axis=1, keepdims=True) + 1e-9)
    bband = np.log10(np.array([bands[bi[k]:bi[k + 1]].mean(axis=0) for k in range(nb)]) + 1e-9)
    lo_b = np.array([env_lo[max(b - 3, 0):b + 4].max() for b in bi[:nb]])
    chg = np.r_[0, 1 - (bch[1:] * bch[:-1]).sum(axis=1)]            # chroma change entering beat k
    lvl = np.interp(bt[:nb], kt, kl)
    rise = np.r_[0, np.diff(lvl)]

    def z(x):
        return (x - np.median(x)) / (x.std() + 1e-9)
    cue = z(chg) + 0.7 * z(lo_b) + 0.3 * z(rise)
    meters = {}
    for meter in (2, 3, 4, 6, 8):
        ph_scores = [float(cue[p::meter].mean()) for p in range(meter)]
        meters[meter] = ph_scores
    # meter choice: compare best-phase contrast (best phase mean - mean of others)
    contrast = {k: max(v) - (sum(v) - max(v)) / (len(v) - 1) for k, v in meters.items()}
    # harmonic-rhythm period from chroma-change autocorrelation (in beats)
    rc = acf(chg)
    hr = {L: float(rc[L]) for L in range(2, 17)}
    # accents
    on_all = env[bi]
    med = np.array([np.median(on_all[max(0, k - 7):k + 7]) for k in range(len(bi))])
    sd = np.array([on_all[max(0, k - 7):k + 7].std() for k in range(len(bi))])
    acc = (on_all - med) / (sd + 1e-9)
    # texture novelty on beat-synchronous features
    F = np.hstack([z(bband), 2 * bch])
    F = (F - F.mean(axis=0)) / (F.std(axis=0) + 1e-9)
    S = F @ F.T / F.shape[1]
    K = 8
    g = np.outer(np.r_[np.ones(K), -np.ones(K)], np.r_[np.ones(K), -np.ones(K)])
    nov = np.zeros(nb)
    for k in range(K, nb - K):
        nov[k] = (S[k - K:k + K, k - K:k + K] * g).sum()
    nov = np.maximum(nov, 0)
    thr = nov.mean() + 1.5 * nov.std()
    changes = [k for k in range(1, nb - 1) if nov[k] > thr and nov[k] >= nov[k - 1] and nov[k] >= nov[k + 1]]
    res = dict(track=str(track_path), range=[A, B], period_s=P, bpm=60 / P,
               ibi_median=float(np.median(ibi)), ibi_std_ms=float(ibi.std() * 1000),
               ibi_p5_p95=[float(np.percentile(ibi, 5)), float(np.percentile(ibi, 95))],
               beats=[round(float(x), 3) for x in bt],
               accent_z=[round(float(x), 2) for x in acc],
               meter_phase_scores={str(k): [round(x, 3) for x in v] for k, v in meters.items()},
               meter_contrast={str(k): round(v, 3) for k, v in contrast.items()},
               chroma_change_acf={str(k): round(v, 3) for k, v in hr.items()},
               cue=[round(float(x), 3) for x in cue],
               novelty=[round(float(x), 2) for x in nov],
               changes_beat_idx=changes,
               changes_t=[round(float(bt[k]), 3) for k in changes])
    curves = dict(t=t, env=env, env_lo=env_lo, kt=kt, kl=kl)
    return res, curves


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # GBK console: file names like Göransson must not crash the print
    ap = argparse.ArgumentParser(description="beat / bar / accent map of one music track")
    ap.add_argument("track")
    ap.add_argument("--start", type=float, default=0.0, help="分析区间起点（曲内秒），比要用的部分前后各多留 5–10 s")
    ap.add_argument("--end", type=float, help="分析区间终点（默认到曲尾）")
    ap.add_argument("--period", default="0.55,0.65", help="拍长搜索范围（秒），默认 0.55–0.65 = 92–109 BPM")
    ap.add_argument("--out", help="json（默认 <曲名>_beats.json 放在当前目录）")
    a = ap.parse_args(argv)
    plo, phi = (float(x) for x in a.period.split(","))
    end = a.end
    if end is None:
        import av
        with av.open(a.track) as c:
            end = float(c.duration / 1_000_000) - 0.5
    res, curves = analyse(a.track, a.start, end, plo, phi)
    out = Path(a.out) if a.out else Path(Path(a.track).stem + "_beats.json")
    out.write_text(json.dumps(res, indent=1), encoding="utf-8")
    np.savez_compressed(out.with_name(out.stem + "_curves.npz"), **curves)
    bt = np.array(res["beats"])
    ibi = np.diff(bt)
    P = res["period_s"]
    print(f"period {P:.4f} s = {60 / P:.2f} BPM; IBI median {np.median(ibi):.4f}, std {ibi.std() * 1000:.1f} ms, "
          f"p5-p95 {np.percentile(ibi, 5):.3f}-{np.percentile(ibi, 95):.3f}")
    # local tempo drift
    for k in range(0, len(bt) - 16, 16):
        seg_ibi = np.diff(bt[k:k + 17])
        print(f"  beats {k:3d}-{k + 16:3d} t {bt[k]:7.2f}-{bt[k + 16]:7.2f}: mean IBI {seg_ibi.mean():.4f} "
              f"({60 / seg_ibi.mean():.1f} BPM) std {seg_ibi.std() * 1000:.0f} ms")
    k = np.arange(len(bt))
    slope, icpt = np.polyfit(k, bt, 1)
    print(f"grid fit: beat k at {icpt:.3f} + {slope:.4f}*k s, residual {np.std(bt - (icpt + slope * k)) * 1000:.0f} ms")
    print("meter contrast:", res["meter_contrast"])
    print("meter phase scores:", res["meter_phase_scores"])
    print("chroma-change ACF (beats):", res["chroma_change_acf"])
    print("texture changes:", res["changes_t"])
    acc = [(f"k{i}", bt[i]) for i, zv in enumerate(res["accent_z"]) if zv >= 2.5]
    print("accents (z >= 2.5):", ", ".join(f"{n} {t:.2f}" for n, t in acc))
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
