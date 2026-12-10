# -*- coding: utf-8 -*-
"""逐镜量静止与黑场：读一条已经按镜头起点对齐好的预览视频（一章一条），给每个镜头算
  motion_end  最后一次画面变化相对镜头起点的秒数
  hold        镜尾静止秒数（= 镜头长度 − motion_end）
  black       全黑秒数（整帧最亮像素 < 25）
  black_tail  镜尾连续全黑秒数
TH（默认 0.015，缩到 214×120 灰度后逐帧平均差）：小数字、小标签变化也算动；关键帧本身的重编码噪声（约 0.01–0.03）不算动。

来历：《光学设计方法史》二轮对时（2026-12-09）的 `animation\\对时\\hold_scan.py`。作者看完对时预览：
“文案还没念完动画就没了。没办法过度到下一章。”——用它把“旁白还在念、画面已经黑了 / 停了很久”的镜头逐镜列出来（那一期的 hold_list.md）。
原脚本写死了项目里的 shot_times.csv 和 preview_<seg>.mp4、按 15 fps 算秒数；这里改成参数，帧率读视频本身。

镜头表 csv 至少要有 shot、start 两列（秒，从预览第 0 帧算）；有 seg 列时用 --seg 只取这一章。最后一镜到视频结尾。

用法（manim 的 venv 或任何装了 PyAV + numpy 的 Python；PyAV 在 Git Bash 下可能崩，用 PowerShell）：
    python -X utf8 hold_scan.py <preview.mp4> <shot_times.csv> [--seg N] [--out hold.csv] [--th 0.015]
入选看哪些：hold ≥ 5 s，或 hold ≥ 4 s 且占镜头 ≥ 50 %，或 black ≥ 0.8 s；章末最后一帧要有画面；旁白中全黑 ≥ 1 s 的应为 0。
"""
import argparse
import csv
import sys

import numpy as np


def scan(video, rows, th=0.015):
    import av
    c = av.open(str(video))
    st = c.streams.video[0]
    rate = float(st.average_rate or st.guessed_rate or 15)
    ts, diffs, mx, kf = [], [], [], []
    prev = None
    for fr in c.decode(video=0):
        a = fr.to_ndarray(format="gray", width=214, height=120).astype(np.int16)
        ts.append(float(fr.pts * st.time_base)); mx.append(int(a.max())); kf.append(bool(fr.key_frame))
        diffs.append(0.0 if prev is None else float(np.abs(a - prev).mean())); prev = a
    c.close()
    ts, diffs, mx, kf = np.array(ts), np.array(diffs), np.array(mx), np.array(kf)
    end_all = ts[-1] + 1 / rate
    out = []
    for k, r in enumerate(rows):
        s0 = float(r["start"]); s1 = float(rows[k + 1]["start"]) if k + 1 < len(rows) else end_all
        m = (ts >= s0 + 1e-3) & (ts < s1 - 1e-3)
        if not m.any():
            continue
        t, d, x, k_ = ts[m], diffs[m], mx[m], kf[m]
        mov = np.where((d > th) & ~k_)[0]          # 关键帧本身的重编码噪声（~0.01–0.03）不算动
        me = (t[mov[-1]] - s0) if len(mov) else 0.0
        blk = (x < 25)
        bt = 0
        for v in blk[::-1]:
            if v:
                bt += 1
            else:
                break
        out.append(dict(seg=r.get("seg", ""), shot=r["shot"], start=round(s0, 2), dur=round(s1 - s0, 2),
                        motion_end=round(me, 2), hold=round(s1 - s0 - me, 2),
                        black=round(blk.sum() / rate, 2), black_tail=round(bt / rate, 2)))
    return out


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # GBK console: file names like Göransson must not crash the print
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("video")
    ap.add_argument("shots_csv")
    ap.add_argument("--seg", help="只取 seg 列等于它的行")
    ap.add_argument("--out", default="hold_scan.csv")
    ap.add_argument("--th", type=float, default=0.015)
    a = ap.parse_args(argv)
    rows = list(csv.DictReader(open(a.shots_csv, encoding="utf-8-sig")))
    if a.seg is not None:
        rows = [r for r in rows if str(r.get("seg", "")).strip() == str(a.seg)]
    rows.sort(key=lambda r: float(r["start"]))
    if not rows:
        raise SystemExit("镜头表里没有行（--seg 对不上？）")
    out = scan(a.video, rows, a.th)
    with open(a.out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    flag = [o for o in out if o["hold"] >= 5 or (o["hold"] >= 4 and o["hold"] >= 0.5 * o["dur"]) or o["black"] >= 0.8]
    print(f"{len(out)} 镜 -> {a.out}；入选 {len(flag)} 镜（hold ≥ 5 s / ≥ 4 s 且过半 / black ≥ 0.8 s）")
    for o in flag:
        print(f"  {o['shot']:<10} dur {o['dur']:6.2f}  hold {o['hold']:5.2f}  black {o['black']:4.2f}  tail {o['black_tail']:4.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
