# -*- coding: utf-8 -*-
"""预告片 / 片尾配乐用的音频小函数（bgm_pick.py、beatmap.py、bgm_mix.py 共用）。只要 numpy、scipy、PyAV。

来历：《光学设计方法史》预告片配乐（2026-12-10）`trailer\\bgm_try\\_scripts\\bgm_analyze.py`（K 计权）和 `bgm_mix.py`（解码、响度、
限幅、压低）里的函数，原来用全局采样率 48 kHz，这里都加了 sr 参数（默认不变）。

  decode(path, sr, layout)      PyAV 解码 + 重采样，返回 (声道, 样本) float32
  read_wav / write_wav          16 bit PCM wav
  kweight(x, sr)                BS.1770 K 计权（一级高架 + 二级高通，RBJ 形式，同 pyloudnorm）
  integrated_lufs(x, sr)        BS.1770 积分响度（400 ms 块、75 % 重叠、−70 绝对门限 + −10 相对门限）
  momentary(x, sr, blk, hop)    K 计权块响度（dB），返回 (块中心秒, dB)
  onset_env(m, sr)              对数幅度谱通量（半波整流），100 Hz 帧率时 hop = sr/100
  limiter(x, ceil_db, sr)       峰值限幅（5 ms 前视、150 ms 释放）
  duck_db(n, intervals, …)      旁白区间压低的 dB 包络（余弦过渡，过渡在旁白之外）
  merge_intervals(iv, gap)      间隔小于 gap 的旁白区间并成一段（不然音乐在两句之间抬起来一下）
  speech_bounds(x, sr)          按响度找开口和收声（−40 dBFS 进、延到 −48 dBFS；预告名言重配核对 vo_check.py 的 on_off）
  speech_regions(x, sr)         整条旁白轨里的说话区间（收进仓库时新加，给 bgm_mix.py --vo-auto 用）
"""
import wave

import numpy as np
from scipy.signal import lfilter

SR = 48000


def decode(path, sr=SR, layout="stereo"):
    import av
    out = []
    with av.open(str(path)) as c:
        st = c.streams.audio[0]
        rs = av.AudioResampler(format="fltp", layout=layout, rate=sr)
        for fr in c.decode(st):
            for o in rs.resample(fr):
                out.append(o.to_ndarray())
        for o in rs.resample(None):
            out.append(o.to_ndarray())
    return np.concatenate(out, axis=1).astype(np.float32)


def read_wav(path, sr=SR):
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == sr and w.getsampwidth() == 2, (path, w.getframerate(), w.getsampwidth())
        ch = w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64) / 32768
    return x.reshape(-1, ch).T


def write_wav(path, x, sr=SR):
    x = np.atleast_2d(x)
    y = np.clip(np.round(x.T * 32767), -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[0])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(y.tobytes())


def kweight_coeffs(fs):
    # BS.1770 stage 1 high shelf + stage 2 high pass (RBJ form, as pyloudnorm)
    G, Q, fc = 3.999843853973347, 0.7071752369554196, 1681.974450955533
    A = 10 ** (G / 40.0)
    w0 = 2 * np.pi * fc / fs
    al = np.sin(w0) / (2 * Q)
    c = np.cos(w0)
    sA = np.sqrt(A)
    b1 = np.array([A * ((A + 1) + (A - 1) * c + 2 * sA * al),
                   -2 * A * ((A - 1) + (A + 1) * c),
                   A * ((A + 1) + (A - 1) * c - 2 * sA * al)])
    a1 = np.array([(A + 1) - (A - 1) * c + 2 * sA * al,
                   2 * ((A - 1) - (A + 1) * c),
                   (A + 1) - (A - 1) * c - 2 * sA * al])
    Q2, fc2 = 0.5003270373238773, 38.13547087602444
    w0 = 2 * np.pi * fc2 / fs
    al = np.sin(w0) / (2 * Q2)
    c = np.cos(w0)
    b2 = np.array([(1 + c) / 2, -(1 + c), (1 + c) / 2])
    a2 = np.array([1 + al, -2 * c, 1 - al])
    return (b1 / a1[0], a1 / a1[0]), (b2 / a2[0], a2 / a2[0])


def kweight(x, fs):
    (b1, a1), (b2, a2) = kweight_coeffs(fs)
    return lfilter(b2, a2, lfilter(b1, a1, x, axis=-1), axis=-1)


def integrated_lufs(x, sr=SR):
    k = kweight(np.atleast_2d(x), sr)
    blk, hop = int(0.4 * sr), int(0.1 * sr)
    p = (k ** 2).sum(axis=0)
    cs = np.concatenate([[0.0], np.cumsum(p)])
    st = np.arange(0, len(p) - blk + 1, hop)
    z = (cs[st + blk] - cs[st]) / blk
    l = -0.691 + 10 * np.log10(z + 1e-15)
    z1 = z[l > -70]
    if len(z1) == 0:
        return -99.0
    rel = -0.691 + 10 * np.log10(z1.mean()) - 10
    z2 = z1[(-0.691 + 10 * np.log10(z1)) > rel]
    return float(-0.691 + 10 * np.log10(z2.mean()))


def momentary(x, blk_s=0.5, hop_s=0.25, sr=SR):
    """K-weighted block loudness (dB), block centres at k*hop+blk/2."""
    k = kweight(np.atleast_2d(x), sr)
    p = (k ** 2).sum(axis=0)
    blk, hop = int(blk_s * sr), int(hop_s * sr)
    cs = np.concatenate([[0.0], np.cumsum(p)])
    st = np.arange(0, len(p) - blk + 1, hop)
    return (st + blk / 2) / sr, -0.691 + 10 * np.log10((cs[st + blk] - cs[st]) / blk + 1e-15)


def onset_env(m, sr=SR, hop=480, nfft=2048):
    m = m.astype(np.float32)
    n = 1 + (len(m) - nfft) // hop
    if n < 2:
        return np.zeros(1)
    idx = (np.arange(n) * hop)[:, None] + np.arange(nfft)[None, :]
    S = np.abs(np.fft.rfft(m[idx] * np.hanning(nfft).astype(np.float32), axis=1))
    L = np.log1p(10 * S[:, 3:400])
    return np.concatenate([[0], np.maximum(np.diff(L, axis=0), 0).sum(axis=1)])


def limiter(x, ceil_db, look_s=0.005, rel_s=0.15, sr=SR):
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    thr = 10 ** (ceil_db / 20)
    n = x.shape[1]
    r = np.minimum(1.0, thr / np.maximum(np.abs(x).max(axis=0), 1e-9))
    L = int(look_s * sr)
    h = minimum_filter1d(r, size=2 * L + 1)
    B = 48
    nb = -(-n // B)
    hp = np.concatenate([h, np.ones(nb * B - n)])
    hb = hp.reshape(nb, B).min(axis=1)
    a = 1 - np.exp(-(B / sr) / rel_s)
    g = np.empty(nb)
    cur = 1.0
    for i in range(nb):
        cur = min(hb[i], cur + (1 - cur) * a)
        g[i] = cur
    gs = uniform_filter1d(np.repeat(g, B)[:n], size=L // 2 * 2 + 1)
    return x * gs, gs


def cos_ramp(n):
    return 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, n))


def take(track, t0, n, sr=SR):
    """n samples starting at track time t0 (zero-padded outside the track)."""
    out = np.zeros((track.shape[0], n))
    i0 = int(round(t0 * sr))
    a, b = max(i0, 0), min(i0 + n, track.shape[1])
    if b > a:
        out[:, a - i0:b - i0] = track[:, a:b]
    return out


def merge_intervals(iv, gap=1.0):
    merged = []
    for a, b in sorted(iv):
        if merged and a - merged[-1][1] < gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def duck_db(n, intervals, duck=-11.0, ramp=0.3, sr=SR):
    """dB envelope: `duck` inside every interval, cosine ramps of `ramp` s finishing at VO in / starting at VO out."""
    ddb = np.zeros(n)
    for a, b in intervals:
        ia, ib = int(round(a * sr)), int(round(b * sr))
        nr = int(ramp * sr)
        ddb[ia:ib] = duck
        r0 = max(ia - nr, 0)
        ddb[r0:ia] = np.minimum(ddb[r0:ia], duck * cos_ramp(ia - r0))
        r1 = min(ib + nr, n)
        ddb[ib:r1] = np.minimum(ddb[ib:r1], duck * cos_ramp(r1 - ib)[::-1])
    return ddb


def speech_bounds(x, sr=SR, thr_db=-40.0, ext_db=-48.0, frame_s=0.005):
    """(开口秒, 收声秒)：5 ms 一帧，响度高于 thr_db 的帧算说话，再向两侧延伸到低于 ext_db 为止（那一期预告重配用的判法）。"""
    m = np.atleast_2d(x).mean(axis=0)
    fl = int(frame_s * sr)
    nf = len(m) // fl
    if nf == 0:
        return None
    db = 20 * np.log10(np.sqrt((m[:nf * fl].reshape(nf, fl) ** 2).mean(axis=1)) + 1e-9)
    on = np.where(db > thr_db)[0]
    if not len(on):
        return None
    i0, i1 = on[0], on[-1]
    while i0 > 0 and db[i0 - 1] > ext_db:
        i0 -= 1
    while i1 < nf - 1 and db[i1 + 1] > ext_db:
        i1 += 1
    return i0 * fl / sr, (i1 + 1) * fl / sr


def speech_regions(x, sr=SR, thr_db=-40.0, min_gap=0.6, frame_s=0.01):
    """整条旁白轨里的说话区间 [(a, b)]：响度高于 thr_db 的帧，间隔小于 min_gap 的连起来。"""
    m = np.atleast_2d(x).mean(axis=0)
    fl = int(frame_s * sr)
    nf = len(m) // fl
    rms = np.sqrt((m[:nf * fl].reshape(nf, fl) ** 2).mean(axis=1) + 1e-20)
    on = 20 * np.log10(rms) > thr_db
    iv, i = [], 0
    while i < nf:
        if on[i]:
            j = i
            while j < nf and on[j]:
                j += 1
            iv.append([i * frame_s, j * frame_s])
            i = j
        else:
            i += 1
    return merge_intervals(iv, min_gap)
