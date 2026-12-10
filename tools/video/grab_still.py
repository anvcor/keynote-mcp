# -*- coding: utf-8 -*-
r"""从一段分段视频（manim 的 section mp4，4K 也行）里挑一张“停住、信息最全、不是黑场”的帧，缩成截图存 PNG。

来历：《光学设计方法史》`animation\对时\grab_still_4k.py`（12-10 裁切修正后重取飞书截图用）。
第五章分支 12-10 重取的 5 张截图全黑：它直接取“镜头末尾 dur − 0.15 s”那一帧，而类的最后一镜在末尾 fade_end 淡到全黑，
其余几镜则是新配音后旧 index 里的 t 落在了淡出 / 黑场里。这里不再用固定时刻，按画面挑：
  1. 整段逐帧解码（PyAV），每帧缩到 480×270 灰度：信息分 = 横竖梯度绝对值之和（噪声底 6），亮像素比例 = 亮度 > 40 的比例；
  2. 段首和第一帧几乎一样的那几帧（上一镜带过来的画面）先不算；
  3. 只在“停住”的帧里挑：和前一帧平均差 < 0.25（0–255 灰度）连续 ≥ 12 帧（60 fps 下 0.2 s），且亮像素比例 ≥ 0.3 %；
     取信息分在最高值 98 % 以内的最靠后一帧；没有停住的帧就取信息分最高的一帧；
  4. 第二遍解码取那一帧的原图，Lanczos 缩到 1920×1080（--size 可改）存 PNG；存完再查一遍亮像素比例，< 0.3 % 就报错退出（不留黑图）。
和原脚本的差别：输出尺寸可改，打印的秒数按视频自己的帧率算（原来写死 60）。

用法（manim 的 venv；PowerShell 或 Git Bash 都行）：
    python grab_still.py <分段.mp4> <输出.png> [--before <旧截图.png>] [--size 1920x1080]
      --before：输出前先把已有的输出文件备份成这个名字（不覆盖已有的备份）
    python grab_still.py --check <stills 目录> [...]    列出亮像素比例 < 0.3 % 的截图
"""
import os
import shutil
import sys

import numpy as np
from PIL import Image

LUMA_T = 40
STATIC_T = 0.25
MIN_HOLD = 12
CARRY_T = 0.5
GRAD_FLOOR = 6
MIN_LIT = 0.003


def _small(frame):
    g = frame.reformat(width=480, height=270, format="gray").to_ndarray().astype(np.float32)
    return g


def _score(g):
    gx = np.abs(np.diff(g, axis=1))
    gy = np.abs(np.diff(g, axis=0))
    return float(np.where(gx > GRAD_FLOOR, gx, 0).sum() + np.where(gy > GRAD_FLOOR, gy, 0).sum())


def pick(path):
    """返回 (帧号, 总帧数, 帧率)。"""
    import av
    scores, lit, diffs, carry = [], [], [], []
    first = prev = None
    with av.open(path) as c:
        st = c.streams.video[0]
        st.thread_type = "AUTO"
        rate = float(st.average_rate or st.guessed_rate or 60)
        for f in c.decode(st):
            g = _small(f)
            if first is None:
                first = g
            scores.append(_score(g))
            lit.append(float((g > LUMA_T).mean()))
            diffs.append(1e9 if prev is None else float(np.abs(g - prev).mean()))
            carry.append(float(np.abs(g - first).mean()) < CARRY_T)
            prev = g
    n = len(scores)
    scores, lit, diffs = np.array(scores), np.array(lit), np.array(diffs)
    k0 = 0
    while k0 < n and carry[k0]:
        k0 += 1
    if k0 >= n:
        k0 = 0
    static = diffs < STATIC_T
    hold = np.zeros(n, bool)
    run = 0
    for i in range(n):
        run = run + 1 if static[i] else 0
        if run >= MIN_HOLD:
            hold[i - run + 1:i + 1] = True
    cand = [i for i in range(k0, n) if hold[i] and lit[i] >= MIN_LIT]
    if not cand:
        cand = [i for i in range(k0, n) if lit[i] >= MIN_LIT] or list(range(n))
    best = max(scores[i] for i in cand)
    i = max(j for j in cand if scores[j] >= 0.98 * best)
    return i, n, rate


def frame_at(path, idx):
    import av
    with av.open(path) as c:
        st = c.streams.video[0]
        st.thread_type = "AUTO"
        for k, f in enumerate(c.decode(st)):
            if k == idx:
                return f.to_image()
    raise IndexError(idx)


def lit_frac(png):
    g = np.asarray(Image.open(png).convert("L"))
    return float((g > LUMA_T).mean())


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    if sys.argv[1] == "--check":
        bad = 0
        for d in sys.argv[2:]:
            for f in sorted(os.listdir(d)):
                if f.endswith(".png") and not f.startswith("_") and "before" not in f:
                    v = lit_frac(os.path.join(d, f))
                    if v < MIN_LIT:
                        bad += 1
                        print(f"DARK {os.path.join(d, f)} {v * 100:.2f}%")
        print(f"{bad} dark stills")
        return 1 if bad else 0
    src, out = sys.argv[1], sys.argv[2]
    before = sys.argv[sys.argv.index("--before") + 1] if "--before" in sys.argv else None
    size = (1920, 1080)
    if "--size" in sys.argv:
        w, h = sys.argv[sys.argv.index("--size") + 1].lower().split("x")
        size = (int(w), int(h))
    idx, n, rate = pick(src)
    im = frame_at(src, idx).convert("RGB").resize(size, Image.LANCZOS)
    if before and os.path.exists(out) and not os.path.exists(before):
        shutil.copy2(out, before)
    tmp = out + ".tmp.png"
    im.save(tmp)
    v = lit_frac(tmp)
    if v < MIN_LIT:
        os.remove(tmp)
        print(f"ERROR {src}: picked frame {idx}/{n} is dark ({v * 100:.2f}% lit); nothing written")
        return 2
    os.replace(tmp, out)
    print(f"{out}  frame {idx}/{n}  t={idx / rate:.3f}s  lit {v * 100:.2f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
