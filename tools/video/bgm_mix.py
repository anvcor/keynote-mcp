# -*- coding: utf-8 -*-
r"""给预告片粗剪试配一段音乐：摆曲子（可拼两段）、对准落点、淡入淡出、归一响度、旁白处压低、限幅，和旁白混好再套回预览视频。

来历：《光学设计方法史》预告片配乐（2026-12-10）`trailer\bgm_try\_scripts\bgm_mix.py`，那一期用它出了 5 版试配给作者挑。
原脚本写死了 5 个候选、预告长度 88.367 s、片名切点 82.367 s 和项目路径；这里都改成参数，每次出一版。
淡入原来按“0–5 s 比响段低 12 dB 以上就从 0 s 极轻进，否则 3.5–5.0 s 进”自动二选一，这里改成 --fade-in 直接给。

一版试配的做法（数字是那一期的默认）：
  音乐床  = 曲子的一段（或几段）摆到时间线上（48 kHz 立体声，PyAV 解码），段间 1.0 s 等功率交叉淡化；
           --land T：在 T 前后（−0.77…+0.83 s）找最后一段里最强的起音，把这一段挪 ≤ 0.8 s 让它正好落在 T（片名那一刀）
  淡入    = --fade-in a,b（默认 0,1.5：冷开头就极轻地进）；淡出 = 最后 --fade-out 秒（默认 1.5，等功率）
  电平    = 压低之前把音乐床归一到 --lufs（默认 −14 LUFS 积分响度，BS.1770 带门限）
  压低    = 旁白区间里 −11 dB（--duck），区间前后 0.3 s 余弦过渡（过渡在旁白之外）；两句之间的空隙 < --merge-gap（默认 1.0 s，
           卡点版用了 1.5）就并成一段，免得音乐在两句之间抬起来一下
  混音    = 旁白轨（整条，和时间线等长的 wav）+ 压低后的音乐，-1 dBFS 峰值限幅（5 ms 前视、150 ms 释放）
  视频    = --video 给了就把预览视频的画面流复制过来，音频 AAC 192k
报告（json）：音乐增益、积分响度、真峰值、限幅最大压缩、旁白比音乐高多少（旁白段中位数和最差 10 %）。
  那一期 5 版试配：旁白比音乐高 13.7–21.5 dB（中位数），最差 10 % 也有 6.3–8.8 dB；混音积分 −12.9 ~ −13.3 LUFS、真峰值 −1.0 dBTP。

旁白区间三选一：
  --vo-csv EDL.csv     取 timeline_in_s / timeline_out_s 两列（--cols 可改）；有 source_file 列时只取音频文件那几行
  --vo-auto            从旁白轨按响度自己找（−40 dBFS，间隔 < 0.6 s 的连起来）
  --vo-intervals "5.77-16.4,16.9-24.6"

用法（numpy、scipy、PyAV；ffmpeg 用 imageio-ffmpeg 自带的，或 --ffmpeg 指定）：
  python -I bgm_mix.py --music "14. Theorists.flac" --piece 0:end:93.75 --vo vo_mix.wav --vo-csv trailer_edl.csv \
                       --land 82.367 --video trailer_rough_480p.mp4 --out try05
    --piece 起:止:偏移  时间线 [起, 止) 这一段用曲内 (偏移 + 时间线秒)；止写 end = 到结尾。拼两段：--piece 0:61.567:102.40 --piece 61.567:end:88.60
  输出 try05.wav、try05.json（有 --video 时还有 try05.mp4）。
"""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_util as A  # noqa: E402

SR = A.SR


def landing_shift(track, st, t_cut, lo, hi, max_shift=0.8):
    """Strongest onset of the piece in timeline [lo, hi] -> shift so it hits t_cut."""
    a = st + lo - 3.0
    seg = A.take(track, a, int((hi - lo + 3.5) * SR)).mean(axis=0)
    e = A.onset_env(seg)
    te = a + np.arange(len(e)) * 0.01 + 2048 / 2 / SR
    base = e[te < st + lo - 0.1]
    z = (e - np.median(base)) / (np.std(base) + 1e-9)
    w = (te >= st + lo) & (te <= st + hi)
    i = int(np.argmax(np.where(w, z, -1e9)))
    d = float(np.clip(t_cut - (te[i] - st), -max_shift, max_shift))
    return d, float(te[i]), float(z[i])


def build_bed(track, pieces, n_total, tl_end, xfade=1.0):
    bed = np.zeros((2, n_total))
    hx = xfade / 2
    for q, (a, b, st) in enumerate(pieces):
        b = tl_end if b is None else b
        ta = a - (hx if q > 0 else 0)
        tb = b + (hx if q < len(pieces) - 1 else 0)
        ia, ib = int(round(ta * SR)), min(int(round(tb * SR)), n_total)
        seg = A.take(track, st + ta, ib - ia)
        g = np.ones(ib - ia)
        nx = int(xfade * SR)
        if q > 0:
            g[:nx] = np.sin(0.5 * np.pi * np.linspace(0, 1, nx))
        if q < len(pieces) - 1:
            g[-nx:] = np.cos(0.5 * np.pi * np.linspace(0, 1, nx))
        bed[:, ia:ib] += seg * g
    return bed


def vo_from_csv(path, cols):
    cin, cout = cols.split(",")
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    aud = (".wav", ".mp3", ".flac", ".m4a", ".aac")
    if rows and "source_file" in rows[0]:
        rows = [r for r in rows if r["source_file"].lower().endswith(aud)]
    return sorted((float(r[cin]), float(r[cout])) for r in rows)


def ffmpeg_exe(given):
    if given:
        return given
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # GBK console: file names like Göransson must not crash the print
    ap = argparse.ArgumentParser(description="one trial BGM mix under a voice-over track")
    ap.add_argument("--music", required=True)
    ap.add_argument("--piece", action="append", required=True, help="tl_from:tl_to|end:track_offset")
    ap.add_argument("--vo", required=True, help="voice-over wav, 48 kHz 16 bit, timeline length (stereo or mono)")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--vo-csv")
    g.add_argument("--vo-auto", action="store_true")
    g.add_argument("--vo-intervals")
    ap.add_argument("--cols", default="timeline_in_s,timeline_out_s")
    ap.add_argument("--merge-gap", type=float, default=1.0)
    ap.add_argument("--land", type=float, help="cut time the strongest onset of the last piece should hit")
    ap.add_argument("--land-window", default="-0.767,0.833", help="search window around --land (s)")
    ap.add_argument("--fade-in", default="0,1.5")
    ap.add_argument("--fade-out", type=float, default=1.5)
    ap.add_argument("--lufs", type=float, default=-14.0)
    ap.add_argument("--duck", type=float, default=-11.0)
    ap.add_argument("--ramp", type=float, default=0.3)
    ap.add_argument("--video")
    ap.add_argument("--ffmpeg")
    ap.add_argument("--out", required=True, help="output stem (writes .wav, .json, .mp4)")
    a = ap.parse_args(argv)

    vo = A.read_wav(a.vo)
    if vo.shape[0] == 1:
        vo = np.vstack([vo, vo])
    n = vo.shape[1]
    tl_end = n / SR
    if a.vo_csv:
        iv = vo_from_csv(a.vo_csv, a.cols)
    elif a.vo_auto:
        iv = [tuple(x) for x in A.speech_regions(vo)]
    else:
        iv = sorted(tuple(float(v) for v in x.split("-")) for x in a.vo_intervals.split(","))
    merged = A.merge_intervals(iv, a.merge_gap)
    print("VO intervals merged for ducking:", [(round(x, 3), round(y, 3)) for x, y in merged])

    track = A.decode(a.music).astype(np.float64)
    pieces = []
    for p in a.piece:
        t0, t1, off = p.split(":")
        pieces.append([float(t0), None if t1 == "end" else float(t1), float(off)])
    info = {}
    if a.land is not None:
        lo, hi = (float(x) for x in a.land_window.split(","))
        d, t_on, z = landing_shift(track, pieces[-1][2], a.land, a.land + lo, a.land + hi)
        info["landing"] = dict(onset_track_s=round(t_on, 2), z=round(z, 1), shift_s=round(-d, 2))
        pieces[-1][2] = round(pieces[-1][2] - d, 3)
    bed = build_bed(track, pieces, n, tl_end)
    env = np.ones(n)
    t = np.arange(n) / SR
    fi = tuple(float(x) for x in a.fade_in.split(","))
    env[t < fi[0]] = 0
    m = (t >= fi[0]) & (t < fi[1])
    env[m] = np.sin(0.5 * np.pi * (t[m] - fi[0]) / (fi[1] - fi[0]))
    fo0 = tl_end - a.fade_out
    m = t >= fo0
    env[m] = np.cos(0.5 * np.pi * np.clip((t[m] - fo0) / a.fade_out, 0, 1))
    bed *= env
    lufs0 = A.integrated_lufs(bed)
    gain_db = a.lufs - lufs0
    bed *= 10 ** (gain_db / 20)
    duck = 10 ** (A.duck_db(n, merged, a.duck, a.ramp) / 20)
    music = bed * duck
    mix = vo + music
    # safety limiter at -1 dBFS: 5 ms look-ahead, 150 ms release
    mix, gl = A.limiter(mix, -1.0)
    from scipy.signal import resample_poly
    gr = float(-20 * np.log10(gl.min()))
    tp = float(20 * np.log10(np.abs(resample_poly(mix, 4, 1, axis=1)).max() + 1e-12))
    sp = float(20 * np.log10(np.abs(mix).max() + 1e-12))
    # VO vs ducked music in speech blocks
    tv, mv = A.momentary(vo, 0.4, 0.1)
    _, mm = A.momentary(music, 0.4, 0.1)
    inside = np.zeros_like(tv, bool)
    for x, y in iv:
        inside |= (tv >= x + 0.2) & (tv <= y - 0.2)
    sel = inside & (mv > -35)
    ratio = mv[sel] - mm[sel]
    out = Path(a.out)
    wav = out.with_suffix(".wav")
    A.write_wav(wav, mix)
    res = dict(music=str(a.music), timeline_s=round(tl_end, 3),
               pieces=[dict(tl_from=x, tl_to=(tl_end if y is None else y), track_in=round(st + x, 3),
                            track_out=round(st + (tl_end if y is None else y), 3), window_start=st)
                       for x, y, st in pieces],
               fade_in_s=fi, bed_lufs_before_gain=round(lufs0, 2), music_gain_db=round(gain_db, 2),
               music_lufs=round(A.integrated_lufs(bed), 2), mix_lufs=round(A.integrated_lufs(mix), 2),
               sample_peak_dbfs=round(sp, 2), true_peak_dbtp=round(tp, 2), limiter_max_gr_db=round(gr, 2),
               vo_over_music_median_db=round(float(np.median(ratio)), 1) if len(ratio) else None,
               vo_over_music_p10_db=round(float(np.percentile(ratio, 10)), 1) if len(ratio) else None,
               wav=str(wav), **info)
    if a.video:
        mp4 = out.with_suffix(".mp4")
        cmd = [ffmpeg_exe(a.ffmpeg), "-y", "-hide_banner", "-loglevel", "error", "-i", str(a.video),
               "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
               "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "-shortest", str(mp4)]
        subprocess.run(cmd, check=True)
        res["mp4"] = str(mp4)
    out.with_suffix(".json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
