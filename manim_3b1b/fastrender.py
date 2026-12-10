"""fastrender：manim 0.21 Cairo 出片加速层（4K60 用）。

不改场景代码，不改 manim 安装目录；在渲染进程里替换几个方法。画面（Cairo 画出的 RGBA）和原版逐像素一致，
变的只是“画好的帧怎么变成视频”：

  1. 颜色转换：原版每帧先整帧拷贝 RGBA，再交给 swscale 单线程转 YUV（4K 约 36 ms）。这里直接从画布用
     numba 多线程转成 BT.709 YUV420（约 6 ms），不再整帧拷贝，静止帧只转一次。流里写明 BT.709 / limited，
     原版不写色彩标记、实际按 BT.601 转，剪辑软件按 709 解读时颜色会偏一点。
  2. 编码：默认 H.265（hevc_nvenc 显卡编码，4K 每帧约 16 ms；原版 x264 medium 约 45 ms），没有 NVIDIA
     显卡自动退回 CPU 的 libx265。几个动画的编码同时进行（max_inflight_encoders = 4）。
  3. 画布复位（每帧把背景拷回画布）改成多线程拷贝。
  4. 全透明的填充 / 描边不再交给 Cairo 画（结果本来就不变）。
  5. ImageMobject 只在图片所在的矩形里合成，原版每张图每帧新建一张整幅透明图再整幅 alpha 合成。

用法（在场景所在目录，用 manim 的 venv）：

    python <本目录>\\fastrender.py render -qk scenes.py MyScene          和 manim 命令行参数完全一样
    python <本目录>\\fastrender.py parallel -j 4 -qk scenes.py MyScene  见 prender.py：拆给几个进程同时画

环境变量：
    FAST_CODEC   auto / hevc（默认：H.265，有 NVENC 用 hevc_nvenc，否则 CPU 的 libx265）
                 | nvenc / h264（H.264 显卡）| x265 | x264 | off（完全不改）
                 H.265 的 mp4 标成 hvc1（QuickTime / Keynote 只认这个），分段拼接后也保持。
    FAST_CQ      NVENC 恒定质量，默认 18（越小越好越大）
    FAST_CRF     x264 / x265 CRF，默认 18 / 20；FAST_PRESET 默认 veryfast / fast
    FAST_INFLIGHT 同时编码的动画数，默认 4
    FAST_X264_THREADS  x264 线程数（prender 按进程数分）

只支持 manim 0.21.0（替换的方法照这个版本的源码写）；版本不对时什么都不改，打一条警告。
"""
from __future__ import annotations

import os
import sys

import numpy as np

import time as _time

_T_MODULE = _time.time()  # 进程启动后第一行 import 的时刻（prender 用来算各进程的启动开销）
_T_SLOT = (None, None)  # 排队拿渲染名额的起止时刻
_DONE = False
_INFO: dict = {}
_RESET_STATS = {"fill": 0, "copy": 0}

SUPPORTED_MANIM = ("0.21.0",)

# ----------------------------------------------------------------------------- numba 内核
import numba as nb  # noqa: E402

# BT.709，limited range（Y 16–235，C 16–240），16 位定点
_KR, _KG, _KB = 0.2126, 0.7152, 0.0722
_SY, _SC = 219.0 / 255.0, 224.0 / 255.0
_YR, _YG, _YB = (round(65536 * _SY * k) for k in (_KR, _KG, _KB))
_UR, _UG, _UB = (round(65536 * _SC * k) for k in (-_KR / (2 * (1 - _KB)), -_KG / (2 * (1 - _KB)), 0.5))
_VR, _VG, _VB = (round(65536 * _SC * k) for k in (0.5, -_KG / (2 * (1 - _KR)), -_KB / (2 * (1 - _KR))))


@nb.njit(parallel=True, cache=True)
def _rgba_to_i420(src, out):
    """src (H, W, 4) uint8 RGBA → out 一维 I420（Y 平面、U 平面、V 平面）。色度取 2×2 平均。"""
    h, w = src.shape[0], src.shape[1]
    ysz = h * w
    hw = w // 2
    csz = (h // 2) * hw
    for j in nb.prange(h // 2):
        for i in range(hw):
            sr = 0
            sg = 0
            sb = 0
            for dy in range(2):
                y = 2 * j + dy
                for dx in range(2):
                    x = 2 * i + dx
                    r = np.int32(src[y, x, 0])
                    g = np.int32(src[y, x, 1])
                    b = np.int32(src[y, x, 2])
                    out[y * w + x] = (_YR * r + _YG * g + _YB * b + 32768 + (16 << 16)) >> 16
                    sr += r
                    sg += g
                    sb += b
            out[ysz + j * hw + i] = (_UR * sr + _UG * sg + _UB * sb + 131072 + (128 << 18)) >> 18
            out[ysz + csz + j * hw + i] = (_VR * sr + _VG * sg + _VB * sb + 131072 + (128 << 18)) >> 18


@nb.njit(parallel=True, cache=True)
def _par_copy(dst, src, nchunks):
    n = src.size
    step = (n + nchunks - 1) // nchunks
    for k in nb.prange(nchunks):
        a = k * step
        b = min(n, a + step)
        dst[a:b] = src[a:b]


# ---- 图片：Pillow PERSPECTIVE 变换（双三次 / 双线性）+ 去预乘 + alpha 合成，照 Pillow 源码逐式重写 ----------
# Geometry.c 的 perspective_transform / bicubic_filter32RGB / bilinear_filter32RGB / ImagingGenericTransform(fill=1)，
# Convert.c 的 rgbA2rgba（预乘）/ rgba2rgbA（去预乘），AlphaComposite.c。2026-12-08 对照 Pillow 12.3：
# 预乘、去预乘穷举 65536 种取值，合成 400 万随机像素，变换 400 组（含整倍缩放、旋转、透视、出界）逐位相同。
@nb.njit(inline="always")
def _ifloor(v):
    if v < 0.0:
        return int(np.floor(v))
    return int(v)


@nb.njit(inline="always")
def _iclip(v, n):
    if v < 0:
        return 0
    if v < n:
        return v
    return n - 1


@nb.njit(inline="always")
def _cubic(v1, v2, v3, v4, d):
    p1 = v2
    p2 = -v1 + v3
    p3 = 2 * (v1 - v2) + v3 - v4
    p4 = -v1 + v2 - v3 + v4
    return p1 + d * (p2 + d * (p3 + d * p4))


@nb.njit(inline="always")
def _bicubic_ch(src, x, y, dx, dy, b):
    sh, sw = src.shape[0], src.shape[1]
    x0 = _iclip(x + 0, sw)
    x1 = _iclip(x + 1, sw)
    x2 = _iclip(x + 2, sw)
    x3 = _iclip(x + 3, sw)
    r = _iclip(y, sh)
    v1 = _cubic(float(src[r, x0, b]), float(src[r, x1, b]), float(src[r, x2, b]), float(src[r, x3, b]), dx)
    if y + 1 >= 0 and y + 1 < sh:
        r = y + 1
        v2 = _cubic(float(src[r, x0, b]), float(src[r, x1, b]), float(src[r, x2, b]), float(src[r, x3, b]), dx)
    else:
        v2 = v1
    if y + 2 >= 0 and y + 2 < sh:
        r = y + 2
        v3 = _cubic(float(src[r, x0, b]), float(src[r, x1, b]), float(src[r, x2, b]), float(src[r, x3, b]), dx)
    else:
        v3 = v2
    if y + 3 >= 0 and y + 3 < sh:
        r = y + 3
        v4 = _cubic(float(src[r, x0, b]), float(src[r, x1, b]), float(src[r, x2, b]), float(src[r, x3, b]), dx)
    else:
        v4 = v3
    v = _cubic(v1, v2, v3, v4, dy)
    if v <= 0.0:
        return 0
    if v >= 255.0:
        return 255
    return int(v)


@nb.njit(inline="always")
def _bilinear_ch(src, x, y, dx, dy, b):
    sh, sw = src.shape[0], src.shape[1]
    x0 = _iclip(x + 0, sw)
    x1 = _iclip(x + 1, sw)
    r = _iclip(y, sh)
    va = float(src[r, x0, b])
    v1 = va + (float(src[r, x1, b]) - va) * dx
    if y + 1 >= 0 and y + 1 < sh:
        r = y + 1
        va = float(src[r, x0, b])
        v2 = va + (float(src[r, x1, b]) - va) * dx
    else:
        v2 = v1
    return int(v1 + (v2 - v1) * dy)


@nb.njit(parallel=True, cache=True)
def _premultiply(src, out):
    h, w = src.shape[0], src.shape[1]
    for y in nb.prange(h):
        for x in range(w):
            a = np.uint32(src[y, x, 3])
            for b in range(3):
                t = np.uint32(src[y, x, b]) * a + np.uint32(128)
                out[y, x, b] = ((t >> 8) + t) >> 8
            out[y, x, 3] = src[y, x, 3]


@nb.njit(parallel=True, cache=True)
def _image_composite(src, canvas, a, bicubic, tx0, ty0, cx0, cy0, w, h):
    """把预乘过的源图 src 按 8 个透视系数 a 变换，取目标图里 [tx0, tx0+w) × [ty0, ty0+h) 这块，去预乘后
    alpha 合成到 canvas[cy0:cy0+h, cx0:cx0+w]。与 Pillow transform → convert('RGBA') → alpha_composite 逐位相同。"""
    sh, sw = src.shape[0], src.shape[1]
    a0, a1, a2, a3, a4, a5, a6, a7 = a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]
    for r in nb.prange(h):
        yy = (ty0 + r) + 0.5
        for c in range(w):
            xx = (tx0 + c) + 0.5
            den = a6 * xx + a7 * yy + 1
            xin = (a0 * xx + a1 * yy + a2) / den
            yin = (a3 * xx + a4 * yy + a5) / den
            if xin < 0.0 or xin >= sw or yin < 0.0 or yin >= sh:
                continue  # 变换外是全透明，合成后画布不变
            xin -= 0.5
            yin -= 0.5
            x = _ifloor(xin)
            y = _ifloor(yin)
            dx = xin - x
            dy = yin - y
            if bicubic:
                x -= 1
                y -= 1
                pr = _bicubic_ch(src, x, y, dx, dy, 0)
                pg = _bicubic_ch(src, x, y, dx, dy, 1)
                pb = _bicubic_ch(src, x, y, dx, dy, 2)
                pa = _bicubic_ch(src, x, y, dx, dy, 3)
            else:
                pr = _bilinear_ch(src, x, y, dx, dy, 0)
                pg = _bilinear_ch(src, x, y, dx, dy, 1)
                pb = _bilinear_ch(src, x, y, dx, dy, 2)
                pa = _bilinear_ch(src, x, y, dx, dy, 3)
            pr &= 255
            pg &= 255
            pb &= 255
            pa &= 255
            if pa == 0:
                continue
            # 去预乘（rgba2rgbA）
            if pa != 255:
                pr = min(255, (255 * pr) // pa)
                pg = min(255, (255 * pg) // pa)
                pb = min(255, (255 * pb) // pa)
            # alpha_composite(dst = 画布, src = 这一像素)
            Y = cy0 + r
            X = cx0 + c
            sa = np.uint32(pa)
            da = np.uint32(canvas[Y, X, 3])
            blend = da * (np.uint32(255) - sa)
            outa255 = sa * np.uint32(255) + blend
            coef1 = sa * np.uint32(255 * 255 * 128) // outa255
            coef2 = np.uint32(255 * 128) - coef1
            t = np.uint32(pr) * coef1 + np.uint32(canvas[Y, X, 0]) * coef2 + np.uint32(0x80 << 7)
            canvas[Y, X, 0] = (((t >> 8) + t) >> 8) >> 7
            t = np.uint32(pg) * coef1 + np.uint32(canvas[Y, X, 1]) * coef2 + np.uint32(0x80 << 7)
            canvas[Y, X, 1] = (((t >> 8) + t) >> 8) >> 7
            t = np.uint32(pb) * coef1 + np.uint32(canvas[Y, X, 2]) * coef2 + np.uint32(0x80 << 7)
            canvas[Y, X, 2] = (((t >> 8) + t) >> 8) >> 7
            t = outa255 + np.uint32(0x80)
            canvas[Y, X, 3] = ((t >> 8) + t) >> 8


@nb.njit(parallel=True, cache=True)
def _lerp_u8(a, b, c1, alpha, out):
    """manim 的 ((1 - alpha) * a + alpha * b).astype(uint8)，同样的两次乘一次加、截断取整，按块并行。"""
    n = a.size
    nch = 64
    step = (n + nch - 1) // nch
    for k in nb.prange(nch):
        lo = k * step
        hi = min(n, lo + step)
        for i in range(lo, hi):
            v = c1 * float(a[i]) + alpha * float(b[i])
            out[i] = np.uint8(int(v))


def warmup() -> float:
    """把所有 numba 内核编译好并写进磁盘缓存（改过本文件后第一次调用要十几秒）。prender 在开进程前调用，
    免得每个进程各编译一遍。返回耗时（秒）。"""
    import time

    t = time.perf_counter()
    a = np.zeros((4, 4, 4), np.uint8)
    rgba_to_i420(a)
    par_copy(a.copy(), a)
    pm = np.empty_like(a)
    _premultiply(a, pm)
    c = np.array([1.0, 0, 0, 0, 1.0, 0, 0, 0])
    _image_composite(pm, a.copy(), c, True, 0, 0, 0, 0, 4, 4)
    _image_composite(pm, a.copy(), c, False, 0, 0, 0, 0, 4, 4)
    _lerp_u8(a.reshape(-1), a.reshape(-1), 0.5, 0.5, np.empty(a.size, np.uint8))
    return time.perf_counter() - t


def rgba_to_i420(frame: np.ndarray) -> np.ndarray:
    h, w = frame.shape[:2]
    out = np.empty((h * 3 // 2, w), dtype=np.uint8)
    _rgba_to_i420(frame, out.reshape(-1))
    return out


def par_copy(dst: np.ndarray, src: np.ndarray) -> None:
    _par_copy(dst.reshape(-1), src.reshape(-1), 32)


def concat_files(input_files, output_file, list_path=None) -> None:
    """几个编码参数相同的 mp4 首尾相接，流复制（不重编码）。H.265 输出标成 hvc1。

    时间戳自己排：第 k 段整体后移“前面各段帧数 × 一帧时长”，段内的 pts / dts 原样保留。原版靠 concat
    demuxer + dts=None 让 libav 推算，带 B 帧的 H.265 在段与段衔接处会差几个刻度（实测两处各少 10/15360 s，
    平均帧率变成 60.0004，剪辑软件可能当成可变帧率）。list_path 不再使用，保留参数只为兼容调用。
    """
    from fractions import Fraction
    from pathlib import Path

    import av

    output_file = Path(output_file)
    # 各段的解码参数（SPS/PPS 等 extradata）必须相同才能直接接；不同就退回 concat demuxer（原版做法）
    extras = set()
    for f in input_files:
        with av.open(str(f)) as inp:
            extras.add(bytes(inp.streams.video[0].codec_context.extradata or b""))
    if len(extras) > 1:
        return _concat_demuxer(input_files, output_file, list_path)

    out = av.open(str(output_file), mode="w")
    try:
        try:
            from manim import __version__ as mv

            out.metadata["comment"] = f"Rendered with Manim Community v{mv} + fastrender"
        except Exception:  # noqa: BLE001
            pass
        dst = None
        tb = None
        offset = Fraction(0)  # 秒
        last_dts = None
        for f in input_files:
            with av.open(str(f)) as inp:
                src = inp.streams.video[0]
                if dst is None:
                    dst = out.add_stream_from_template(template=src)
                    if src.codec_context.name in ("hevc", "h265"):
                        dst.codec_context.codec_tag = "hvc1"
                    tb = src.time_base
                rate = src.base_rate or src.average_rate or src.guessed_rate
                frame = 1 / Fraction(rate)
                stb = src.time_base
                n = 0
                for packet in inp.demux(src):
                    if packet.dts is None or packet.size == 0:
                        continue
                    pts = packet.pts if packet.pts is not None else packet.dts
                    pts = round((pts * stb + offset) / tb)
                    dts = round((packet.dts * stb + offset) / tb)
                    if last_dts is not None and dts <= last_dts:
                        dts = last_dts + 1
                    if pts < dts:
                        pts = dts
                    packet.pts, packet.dts = pts, dts
                    packet.time_base = tb
                    packet.stream = dst
                    out.mux(packet)
                    last_dts = dts
                    n += 1
                offset += n * frame
    finally:
        out.close()


def _concat_demuxer(input_files, output_file, list_path=None) -> None:
    """原版 manim 的拼法（concat demuxer，dts 交给 libav），只补 hvc1 标记。各段解码参数不同时用。"""
    from pathlib import Path

    import av

    output_file = Path(output_file)
    list_path = Path(list_path) if list_path else output_file.with_suffix(".concat.txt")
    with list_path.open("w", encoding="utf-8") as fp:
        fp.write("# This file is used internally by FFMPEG.\n")
        for p in input_files:
            fp.write(f"file 'file:{Path(p).as_posix()}'\n")
    inp = av.open(str(list_path), options={"safe": "0", "an": "1"}, format="concat")
    try:
        src = inp.streams.video[0]
        out = av.open(str(output_file), mode="w")
        try:
            dst = out.add_stream_from_template(template=src)
            if src.codec_context.name in ("hevc", "h265"):
                dst.codec_context.codec_tag = "hvc1"
            for packet in inp.demux(src):
                if packet.dts is None:
                    continue
                packet.dts = None
                packet.stream = dst
                out.mux(packet)
        finally:
            out.close()
    finally:
        inp.close()


# ----------------------------------------------------------------------------- SVG 磁盘缓存的大小上限
def prune_svg_cache(svg_dir, cap_mb=None, every_s=600.0) -> tuple[int, int]:
    """SVG 解析缓存超过上限（FAST_SVG_CACHE_MB，默认 1024 MB）时，按“最近一次用到”的时间从旧往新删，
    删到上限的 80%。命中时会 touch 文件，所以常用的公式留得住。几个进程同时开工时只有一个真的去扫：
    目录里的 .pruned 标记 every_s 秒内刷新过就跳过。正被别的进程读的文件删不掉就跳过（读的一方失败了会
    自己退回重新解析）。返回 (删掉的文件数, 删前总字节数)。"""
    from pathlib import Path as _P

    d = _P(svg_dir)
    if cap_mb is None:
        try:
            cap_mb = float(os.environ.get("FAST_SVG_CACHE_MB", "1024"))
        except ValueError:
            cap_mb = 1024.0
    if cap_mb <= 0 or not d.is_dir():
        return 0, 0
    mark = d / ".pruned"
    try:
        if every_s and mark.exists() and _time.time() - mark.stat().st_mtime < every_s:
            return 0, 0
        mark.touch()
    except OSError:
        return 0, 0
    entries = []
    total = 0
    try:
        with os.scandir(d) as it:
            for e in it:
                if e.name.endswith(".pkl") and e.is_file():
                    st = e.stat()
                    entries.append((st.st_mtime, st.st_size, e.path))
                    total += st.st_size
    except OSError:
        return 0, 0
    cap = cap_mb * 1024 * 1024
    if total <= cap:
        return 0, total
    entries.sort()  # 最久没用的在前
    target, size, removed = 0.8 * cap, total, 0
    for _, sz, p in entries:
        if size <= target:
            break
        try:
            os.remove(p)
            size -= sz
            removed += 1
        except OSError:
            pass
    return removed, total


# ----------------------------------------------------------------------------- 编码器选择
def _nvenc_ok(codec: str) -> bool:
    if os.environ.get("FAST_CODEC_OK") == codec:
        return True  # prender 的父进程已经试过，分进程不再各开一次显卡编码器（每次约 0.3–1 s）
    import av

    try:
        with av.open(os.devnull, mode="w", format="mp4") as oc:
            st = oc.add_stream(codec, rate=60)
            st.pix_fmt = "yuv420p"
            st.width, st.height = 256, 256
            f = av.VideoFrame.from_ndarray(np.zeros((384, 256), np.uint8), format="yuv420p")
            list(st.encode(f))
            list(st.encode())
        return True
    except Exception:  # noqa: BLE001
        return False


def _pick_codec() -> tuple[str, dict]:
    want = os.environ.get("FAST_CODEC", "auto").lower()
    cq = os.environ.get("FAST_CQ", "18")
    # 默认 p1：4K H.265 中段复杂画面实测 Y-PSNR p1 59.8 / p3 59.9 / p5 60.0 dB，码率 5.2 / 3.2 / 3.1 Mbit/s；
    # 显卡只有一个编码单元，4 路总吞吐 p1 约 190 帧/秒、p3 120、p5 68。静止画面（wait）每帧也要完整编码一次，
    # 单进程 4K 导出第三章 EquationsToMin：p1 84.8 s、p3 95.5 s。p1/p3 的参数集不同，同一场景里不能混用。
    nv_opts = {"preset": os.environ.get("FAST_NV_PRESET", "p1"), "tune": "hq", "rc": "vbr", "cq": cq, "b": "0"}
    x264 = ("libx264", {"crf": os.environ.get("FAST_CRF", "18"), "preset": os.environ.get("FAST_PRESET", "veryfast")})
    if os.environ.get("FAST_X264_THREADS"):
        x264[1]["threads"] = os.environ["FAST_X264_THREADS"]
    if want in ("x264", "libx264"):
        return x264
    if want in ("auto", "hevc", "hevc_nvenc", "h265", "x265", "libx265"):
        # 默认 H.265（2026-12-08 作者定）：有 NVENC 用显卡，没有就 CPU 的 libx265（4K 下慢，可改 FAST_CODEC=x264）
        if want not in ("x265", "libx265") and _nvenc_ok("hevc_nvenc"):
            return ("hevc_nvenc", nv_opts)
        if want not in ("x265", "libx265"):
            print("fastrender: 没有可用的 NVENC，H.265 改用 CPU 的 libx265（慢）", file=sys.stderr)
        x265_opts = {
            "crf": os.environ.get("FAST_CRF", "20"),
            "preset": os.environ.get("FAST_PRESET", "fast"),
            "x265-params": "log-level=error",
        }
        return ("libx265", x265_opts)
    if want in ("nvenc", "h264_nvenc", "h264"):
        if _nvenc_ok("h264_nvenc"):
            return ("h264_nvenc", nv_opts)
        print("fastrender: NVENC 不可用，改用 libx264", file=sys.stderr)
        return x264
    return x264


# ----------------------------------------------------------------------------- 安装补丁
def enable() -> dict:
    """替换 manim 的几个方法。重复调用无害。返回生效的设置。"""
    global _DONE
    if _DONE:
        return _INFO
    if os.environ.get("FAST_CODEC", "").lower() == "off":
        _DONE = True
        _INFO["enabled"] = False
        return _INFO

    import av
    from PIL import Image

    import manim
    from manim import config
    from manim.camera import camera as cam_mod
    from manim.camera.camera import Camera
    from manim.renderer.cairo_renderer import CairoRenderer
    from manim.scene import scene_file_writer as sfw

    if manim.__version__ not in SUPPORTED_MANIM:
        print(f"fastrender: manim {manim.__version__} 不在 {SUPPORTED_MANIM} 里，不启用加速", file=sys.stderr)
        _DONE = True
        _INFO["enabled"] = False
        return _INFO

    codec, codec_opts = _pick_codec()
    _INFO.update(enabled=True, codec=codec, options=codec_opts)

    if os.environ.get("FAST_INFLIGHT"):
        config.max_inflight_encoders = max(1, int(os.environ["FAST_INFLIGHT"]))
    elif config.max_inflight_encoders < 4:
        config.max_inflight_encoders = 4

    # ---- 1. 视频流：yuv420p + BT.709 标记 + 选定的编码器 ---------------------------------
    orig_open = sfw.SceneFileWriter.open_partial_movie_stream

    def open_partial_movie_stream(self, file_path=None):
        if config.movie_file_extension != ".mp4" or config.transparent:
            self._fast = False
            return orig_open(self, file_path)
        if file_path is None:
            file_path = self.partial_movie_files[self.renderer.num_plays]
            if file_path is None:
                raise RuntimeError("open_partial_movie_stream() called for a play that has no partial movie file path.")
        path_key = str(file_path)
        if path_key in self._inflight_by_path:
            self._join_job_and_drain_on_failure(self._inflight_by_path[path_key])
        self.partial_movie_file_path = file_path

        container = av.open(file_path, mode="w")
        stream = container.add_stream(codec, rate=sfw.to_av_frame_rate(config.frame_rate), options=dict(codec_opts))
        stream.pix_fmt = "yuv420p"
        stream.width = config.pixel_width
        stream.height = config.pixel_height
        cc = stream.codec_context
        cc.colorspace = 1  # AVCOL_SPC_BT709
        cc.color_primaries = 1  # AVCOL_PRI_BT709
        cc.color_trc = 1  # AVCOL_TRC_BT709
        cc.color_range = 1  # AVCOL_RANGE_MPEG (limited)
        if "hevc" in codec or "265" in codec:
            cc.codec_tag = "hvc1"  # QuickTime / Keynote 只认 hvc1
        queue_size = 0 if config.max_inflight_encoders == 1 else config.encoder_queue_size
        self._current_encode_job = sfw._PartialMovieEncodeJob(
            path=file_path,
            animation_index=self.renderer.num_plays,
            container=container,
            stream=stream,
            frame_queue_size=queue_size,
        )
        self._current_encode_job._fast = True
        self._fast = True

    sfw.SceneFileWriter.open_partial_movie_stream = open_partial_movie_stream

    # ---- 2. 写帧：RGBA 画布 → I420（同步，立刻得到新缓冲，画布可以接着画下一帧） ----------------
    orig_write = sfw.SceneFileWriter.write_frame

    def write_frame(self, frame_or_renderer, num_frames=1):
        job = getattr(self, "_current_encode_job", None)
        fr = frame_or_renderer
        if (
            job is not None
            and getattr(job, "_fast", False)
            and sfw.write_to_movie()
            and not sfw.is_png_format()
            and isinstance(fr, np.ndarray)
            and fr.ndim == 3
            and fr.shape[2] == 4
            and fr.dtype == np.uint8
            and fr.shape[0] % 2 == 0
            and fr.shape[1] % 2 == 0
        ):
            if job.failed:
                job.seal()
                self._current_encode_job = None
                job.join()
            job.put(num_frames, rgba_to_i420(fr))
            return
        if isinstance(fr, np.ndarray):
            fr = fr.copy()  # 画布可能是活的（见 render 补丁），原版路径要自己的拷贝
        return orig_write(self, fr, num_frames)

    sfw.SceneFileWriter.write_frame = write_frame

    orig_encode = sfw._PartialMovieEncodeJob._encode_and_write_frame

    def _encode_and_write_frame(self, frame, num_frames):
        if frame.ndim != 2:
            return orig_encode(self, frame, num_frames)
        w = frame.shape[1]
        for _ in range(num_frames):
            vf = av.VideoFrame.from_numpy_buffer(frame, format="yuv420p", width=w)
            vf.colorspace = 1
            vf.color_range = 1
            for packet in self.stream.encode(vf):
                self.container.mux(packet)

    sfw._PartialMovieEncodeJob._encode_and_write_frame = _encode_and_write_frame

    # ---- 3. 渲染器：画好的画布直接交给 write_frame（它当场转换），不再整帧拷贝 --------------------
    def render(self, scene, time, moving_mobjects=None):
        # 跳过的动画（-n 切段、shots 的 SHOTS、-s）原版也画一帧再丢掉；这里不画。-s 的最后一帧由
        # scene_finished 另画，不受影响。
        if self.skip_animations:
            self._fr_skipped_renders = getattr(self, "_fr_skipped_renders", 0) + 1
            if probe_out:
                # 探测：画这个动画的终态帧，量一帧要画多久（画两次取快的，去掉第一次的加载开销），
                # prender 按它估算每个动画的成本
                import time as _t

                best = None
                for _ in range(2):
                    t = _t.perf_counter()
                    self.update_frame(scene, moving_mobjects)
                    d = _t.perf_counter() - t
                    best = d if best is None else min(best, d)
                    self._fr_probe_draw_total = getattr(self, "_fr_probe_draw_total", 0.0) + d
                self._fr_probe_draw = best
            return
        self.update_frame(scene, moving_mobjects)
        self.add_frame(self.camera.pixel_array)

    # ---- 3a. 跳过的动画照“真的渲染了”推进场景时钟 renderer.time -----------------------------------------
    # 原版渲染时每帧 time += 1/fps（动画时长凑成整帧），跳过时 time += 精确时长，两者每个动画差零点几帧。
    # 场景里按 renderer.time 算时长的（shots.py 的补齐、at_cue、drift）在跳过之后就和整段渲染不一样：
    # 第四章 Fig77Feder 并行时 741 帧对不上。这里对跳过的 play 按渲染时的同样浮点运算推进时钟。
    from manim.animation.animation import Wait

    orig_rplay = CairoRenderer.play

    def rplay(self, scene, *args, **kwargs):
        t0 = self.time
        self._fr_skipped_renders = 0
        orig_rplay(self, scene, *args, **kwargs)
        if not self.skip_animations or os.environ.get("FAST_SKIP_TIME") == "exact":
            return
        dt = 1 / self.camera.frame_rate
        anims = scene.animations or []
        if scene.is_current_animation_frozen_frame():
            self.time = t0 + int(scene.duration / dt) * dt
            return
        if len(anims) == 1 and isinstance(anims[0], Wait) and anims[0].stop_condition is not None:
            n = self._fr_skipped_renders  # wait_until：跳过时也逐帧走，数实际走了几帧
        else:
            n = len(np.arange(0, scene.duration, 1 / config["frame_rate"]))
        t = t0
        for _ in range(n):
            t += dt
        self.time = t

    CairoRenderer.play = rplay

    # ---- 3b. 时间线（prender 用）：启动、导入场景、重走跳过的动画、渲染、收尾各花多久 -------------------------
    tl_out = os.environ.get("FAST_TIMELINE_OUT")
    if tl_out:
        import atexit
        import json

        from manim.scene.scene import Scene as _Scene

        tl = {"module": _T_MODULE, "slot": list(_T_SLOT), "enabled": _time.time(), "construct": None, "first_render": None,
              "render_end": None, "plays_skipped": 0, "plays_rendered": 0}
        orig_scene_render = _Scene.render

        def scene_render(self, *a, **k):
            tl["construct"] = _time.time()
            return orig_scene_render(self, *a, **k)

        _Scene.render = scene_render
        inner_play = CairoRenderer.play

        def tl_play(self, scene, *args, **kwargs):
            t0 = _time.time()
            inner_play(self, scene, *args, **kwargs)
            if self.skip_animations:
                tl["plays_skipped"] += 1
            else:
                tl["plays_rendered"] += 1
                if tl["first_render"] is None:
                    tl["first_render"] = t0
                tl["render_end"] = _time.time()

        CairoRenderer.play = tl_play

        def tl_dump():
            tl["exit"] = _time.time()
            with open(tl_out, "w", encoding="utf8") as f:
                json.dump(tl, f)

        atexit.register(tl_dump)

    orig_ssfd = CairoRenderer.save_static_frame_data

    def save_static_frame_data(self, scene, static_mobjects):
        if self.skip_animations:
            self.static_image = None
            return None
        return orig_ssfd(self, scene, static_mobjects)

    CairoRenderer.save_static_frame_data = save_static_frame_data

    def freeze_current_frame(self, duration):
        dt = 1 / self.camera.frame_rate
        self.add_frame(self.camera.pixel_array, num_frames=int(duration / dt))

    CairoRenderer.render = render
    CairoRenderer.freeze_current_frame = freeze_current_frame

    # ---- 4. 画布复位：多线程拷贝 ----------------------------------------------------------------
    orig_set_pixel_array = Camera.set_pixel_array

    reset_mode = os.environ.get("FAST_RESET", "fill")
    _RESET_STATS["mode"] = reset_mode

    def _uniform_value(arr):
        """arr 每个像素都相同时返回那个像素的 uint32 值，否则 None。结果按数组对象缓存（背景不会原地改）。"""
        cached = getattr(_uniform_value, "cache", None)
        if cached is not None and cached[0] is arr:
            return cached[1]
        flat = arr.reshape(-1, arr.shape[-1])
        val = arr.view(np.uint32).reshape(-1)[0] if np.all(flat == flat[0]) else None
        _uniform_value.cache = (arr, val)
        return val

    def set_pixel_array(self, pixel_array, convert_from_floats=False):
        pa = getattr(self, "pixel_array", None)
        if (
            not convert_from_floats
            and isinstance(pixel_array, np.ndarray)
            and pa is not None
            and pa.shape == pixel_array.shape
            and pa.dtype == pixel_array.dtype == np.uint8
            and pa.ndim == 3
            and pa.shape[2] == 4
            and pa.flags.c_contiguous
            and pixel_array.flags.c_contiguous
        ):
            if reset_mode == "numba":
                par_copy(pa, pixel_array)
                return
            # 纯色背景：直接按那个颜色填（只写不读，4K 约 1.4 ms）；其余用 memcpy（单线程 np.copyto 实测
            # 比多线程 numba 拷贝快：2.5 ms 对 5 ms）
            val = _uniform_value(pixel_array) if pixel_array is getattr(self, "background", None) else None
            if val is not None:
                pa.view(np.uint32).reshape(-1).fill(val)
                _RESET_STATS["fill"] += 1
            else:
                np.copyto(pa, pixel_array)
                _RESET_STATS["copy"] += 1
            return
        return orig_set_pixel_array(self, pixel_array, convert_from_floats)

    Camera.set_pixel_array = set_pixel_array

    if os.environ.get("FAST_STATS"):
        import atexit

        atexit.register(lambda: print(f"fastrender stats: reset {_RESET_STATS}", file=sys.stderr))

    # ---- 5. 全透明的填充 / 描边不画（ctx 的线型状态照原样设置，后面的对象不受影响） ----------------
    def apply_fill(self, ctx, vmobject):
        rgbas = self.get_fill_rgbas(vmobject)
        if len(rgbas) and not np.any(rgbas[:, 3] > 0):
            return self
        self.set_cairo_context_color(ctx, rgbas, vmobject)
        ctx.fill_preserve()
        return self

    def apply_stroke(self, ctx, vmobject, background=False):
        width = vmobject.get_stroke_width(background)
        if width == 0:
            return self
        rgbas = self.get_stroke_rgbas(vmobject, background=background)
        visible = not (len(rgbas) and not np.any(rgbas[:, 3] > 0))
        if visible:
            self.set_cairo_context_color(ctx, rgbas, vmobject)
        ctx.set_line_width(width * self.cairo_line_width_multiple * (self.frame_width / self.frame_width))
        if vmobject.joint_type != cam_mod.LineJointType.AUTO:
            ctx.set_line_join(cam_mod.LINE_JOIN_MAP[vmobject.joint_type])
        if vmobject.cap_style != cam_mod.CapStyleType.AUTO:
            ctx.set_line_cap(cam_mod.CAP_STYLE_MAP[vmobject.cap_style])
        if visible:
            ctx.stroke_preserve()
        return self

    Camera.apply_fill = apply_fill
    Camera.apply_stroke = apply_stroke

    # ---- 6. ImageMobject：只在目标矩形里合成 ------------------------------------------------------
    fast_images = os.environ.get("FAST_IMAGES", "1") != "0"

    def display_image_mobject(self, image_mobject, pixel_array):
        sub_image = Image.fromarray(image_mobject.get_pixel_array(), mode="RGBA")
        original_coords = np.array(
            [[0, 0], [sub_image.width, 0], [0, sub_image.height], [sub_image.width, sub_image.height]]
        )
        target_coords = self.points_to_subpixel_coords(image_mobject, image_mobject.points)
        int_target_coords = target_coords.astype(np.int64)
        shift_vector = np.array(
            [min(*[x for x, y in int_target_coords]), min(*[y for x, y in int_target_coords])]
        )
        target_coords -= shift_vector
        int_target_coords -= shift_vector
        target_size = (max(*[x for x, y in int_target_coords]), max(*[y for x, y in int_target_coords]))

        ordered_vertices = [target_coords[i] for i in (0, 1, 3, 2)]
        sides = [ordered_vertices[(i + 1) % 4] - ordered_vertices[i] for i in range(4)]
        side_lengths_in_pixels = np.linalg.norm(sides, axis=1)
        longest_side_index = np.argmax(side_lengths_in_pixels)
        longest_side = sides[longest_side_index]
        longest_side_length_in_pixels = side_lengths_in_pixels[longest_side_index]
        if longest_side_length_in_pixels == 0:
            return
        previous_side = sides[(longest_side_index - 1) % 4]
        next_side = sides[(longest_side_index - 1) % 4]
        h1 = abs(cam_mod.cross2d(longest_side, previous_side)) / longest_side_length_in_pixels
        h2 = abs(cam_mod.cross2d(longest_side, next_side)) / longest_side_length_in_pixels
        if max(h1, h2) < 0.5:
            return

        homography_matrix = []
        for (x, y), (X, Y) in zip(target_coords, original_coords, strict=True):
            homography_matrix.append([x, y, 1, 0, 0, 0, -X * x, -X * y])
            homography_matrix.append([0, 0, 0, x, y, 1, -Y * x, -Y * y])
        A = np.array(homography_matrix, dtype=np.float64)
        b = original_coords.reshape(8).astype(np.float64)
        try:
            coeffs = np.linalg.solve(A, b)
        except np.linalg.LinAlgError:
            return

        H, W = pixel_array.shape[:2]
        x0, y0 = int(shift_vector[0]), int(shift_vector[1])
        cx0, cy0 = max(x0, 0), max(y0, 0)
        cx1, cy1 = min(x0 + target_size[0], W), min(y0 + target_size[1], H)
        rs = image_mobject.resampling_algorithm
        src_arr = image_mobject.get_pixel_array()
        if (
            rs in (Image.Resampling.BICUBIC, Image.Resampling.BILINEAR)
            and fast_images
            and isinstance(src_arr, np.ndarray)
            and src_arr.dtype == np.uint8
            and src_arr.ndim == 3
            and src_arr.shape[2] == 4
            and pixel_array.dtype == np.uint8
            and pixel_array.ndim == 3
            and pixel_array.shape[2] == 4
            and target_size[0] > 0
            and target_size[1] > 0
        ):
            # numba 版：只算画面里看得见的那块，直接合成进画布（和下面 Pillow 的做法逐位相同）
            if cx0 >= cx1 or cy0 >= cy1:
                return
            src_pm = np.empty(src_arr.shape, np.uint8)
            _premultiply(np.ascontiguousarray(src_arr), src_pm)
            _image_composite(
                src_pm, pixel_array, np.ascontiguousarray(coeffs, dtype=np.float64),
                rs == Image.Resampling.BICUBIC, cx0 - x0, cy0 - y0, cx0, cy0, cx1 - cx0, cy1 - cy0,
            )
            return

        sub_image = sub_image.transform(
            size=target_size,
            method=Image.Transform.PERSPECTIVE,
            data=coeffs,
            resample=image_mobject.resampling_algorithm,
        )
        # 原版：整幅透明图上 paste 这块，再和整幅画布 alpha_composite。透明处 alpha_composite 原样保留底图，
        # 所以只合成这块矩形（裁到画面内）结果相同。
        H, W = pixel_array.shape[:2]
        x0, y0 = int(shift_vector[0]), int(shift_vector[1])
        x1, y1 = x0 + target_size[0], y0 + target_size[1]
        cx0, cy0, cx1, cy1 = max(x0, 0), max(y0, 0), min(x1, W), min(y1, H)
        if cx0 >= cx1 or cy0 >= cy1:
            return
        sub = sub_image.crop((cx0 - x0, cy0 - y0, cx1 - x0, cy1 - y0))
        region = np.ascontiguousarray(pixel_array[cy0:cy1, cx0:cx1])
        out = Image.alpha_composite(Image.fromarray(region, mode="RGBA"), sub)
        pixel_array[cy0:cy1, cx0:cx1] = np.asarray(out, dtype=np.uint8)

    Camera.display_image_mobject = display_image_mobject

    # ---- 6a. ImageMobject 的颜色插值 ---------------------------------------------------------------------
    # 照片做 Transform（缩放、移动、淡入淡出）时，manim 每帧都对整张照片算 ((1-α)·a + α·b).astype(uint8)，
    # 起止两份一样也照算：一张 3000×2000 RGBA 每帧 199 ms、临时分配几个 190 MB 的浮点数组。numba 版同样的
    # 浮点运算和截断，7.5 ms，逐位相同（65536 种数值组合 × 203 个 α 穷举 + 随机数组）。α 不在 [0, 1] 时用原版。
    from manim.mobject.types.image_mobject import ImageMobject
    from manim.utils.bezier import interpolate as _interp

    orig_img_ic = ImageMobject.interpolate_color

    def img_interpolate_color(self, mobject1, mobject2, alpha):
        a = getattr(mobject1, "pixel_array", None)
        b = getattr(mobject2, "pixel_array", None)
        if (
            type(self) is not ImageMobject
            or not isinstance(mobject1, ImageMobject)
            or not isinstance(mobject2, ImageMobject)
            or not isinstance(a, np.ndarray)
            or not isinstance(b, np.ndarray)
            or a.shape != b.shape
            or a.dtype != np.uint8
            or b.dtype != np.uint8
            or np.dtype(self.pixel_array_dtype) != np.uint8
            or np.ndim(alpha) != 0
            or not (0.0 <= float(alpha) <= 1.0)
        ):
            return orig_img_ic(self, mobject1, mobject2, alpha)
        self.fill_opacity = _interp(mobject1.fill_opacity, mobject2.fill_opacity, alpha)
        self.stroke_opacity = _interp(mobject1.stroke_opacity, mobject2.stroke_opacity, alpha)
        out = np.empty(a.shape, np.uint8)
        al = float(alpha)
        _lerp_u8(np.ascontiguousarray(a).reshape(-1), np.ascontiguousarray(b).reshape(-1), 1 - al, al, out.reshape(-1))
        self.pixel_array = out
        return self

    ImageMobject.interpolate_color = img_interpolate_color

    # ---- 6b. 曲线分段长度缓存 -------------------------------------------------------------------------
    # point_from_proportion 每调用一次都把整条曲线所有段的长度重算一遍（每段 10 个采样点）。沿曲线取几千个点
    # （ch1_common.check_curves 的排版检查、MoveAlongPath）时这是 O(点数 × 段数)：第三章 EquationsToMin
    # 108 s 的 construct 里 99 s 花在这里。点没变时直接复用上一次原函数算出的结果，数值完全相同。
    import weakref

    from manim.mobject.types.vectorized_mobject import VMobject

    len_cache = weakref.WeakKeyDictionary()
    orig_gcfwl = VMobject.get_curve_functions_with_lengths

    def get_curve_functions_with_lengths(self, **kwargs):
        pts = self.points
        try:
            key = (
                pts.__array_interface__["data"][0],
                pts.shape,
                pts.dtype.str,
                hash(pts.tobytes()),
                tuple(sorted(kwargs.items())),
            )
            hit = len_cache.get(self)
        except Exception:  # noqa: BLE001
            return orig_gcfwl(self, **kwargs)
        if hit is not None and hit[0] == key:
            return iter(hit[1])
        res = tuple(orig_gcfwl(self, **kwargs))
        try:
            len_cache[self] = (key, res)
        except TypeError:
            pass
        return iter(res)

    VMobject.get_curve_functions_with_lengths = get_curve_functions_with_lengths

    # ---- 6c. 复制对象：公式 / 文字的每一笔都挂着解析 SVG 时的 svgelements Path（几百上千个点和曲线段），
    # 只在创建时 handle_commands 用一次，之后没人读也没人改；原版每次 copy() 都把它逐个深拷贝：一个小公式
    # 5 ms、一行文字 17 ms，第三章 EquationsToMin 的 construct 里 deepcopy 占 5 s（变换动画开始时复制起止对象）。
    # 改成复制时共用同一个 Path；ManimColor 直接拷内部数组，不走通用的 __reduce_ex__ 反射。
    import copy as _copy

    try:
        import svgelements as _se

        _copy._deepcopy_dispatch[_se.Path] = _copy._deepcopy_atomic
    except Exception:  # noqa: BLE001
        pass

    from manim.utils.color import ManimColor

    if "__deepcopy__" not in ManimColor.__dict__ and not hasattr(ManimColor, "__slots__"):

        def _mc_deepcopy(self, memo):
            new = self.__class__.__new__(self.__class__)
            memo[id(self)] = new
            for k, v in self.__dict__.items():
                new.__dict__[k] = v.copy() if isinstance(v, np.ndarray) else _copy.deepcopy(v, memo)
            return new

        ManimColor.__deepcopy__ = _mc_deepcopy

    # ---- 6d. SVG 解析结果的跨进程磁盘缓存（公式、文字） --------------------------------------------------
    # manim 自带的 SVG 缓存只在一个进程里有效（键是 Python hash()，每个进程不一样），每个渲染进程、并行的
    # 每个分进程都要把用到的公式重新解析一遍（一个 30–400 ms）。这里把解析结果按 SVG 的路径、修改时间、大小
    # 和 manim 的配置算 SHA-1 存盘；命中时塞进 manim 自己的内存缓存，走它原有的“缓存命中”分支。
    if os.environ.get("FAST_SVG_CACHE", "1") != "0":
        import hashlib
        import pickle
        from pathlib import Path as _Path

        from manim.mobject.svg import svg_mobject as _svgm
        from manim.utils.iterables import hash_obj as _hash_obj

        svg_dir = _Path(
            os.environ.get("FAST_SVG_CACHE_DIR")
            or ("E:\\claude_cache\\manim_svgcache" if os.path.isdir("E:\\claude_cache") else os.path.join(
                __import__("tempfile").gettempdir(), "manim_svgcache"))
        )
        orig_init_svg = _svgm.SVGMobject.init_svg_mobject
        prune_svg_cache(svg_dir)

        def init_svg_mobject(self, use_svg_cache):
            if not use_svg_cache:
                return orig_init_svg(self, use_svg_cache)
            try:
                hv = _hash_obj(self.hash_seed)
                if hv in _svgm.SVG_HASH_TO_MOB_MAP:
                    return orig_init_svg(self, use_svg_cache)
                fp = self.get_file_path()
                st = os.stat(fp)
                key = hashlib.sha1(
                    repr((manim.__version__, "svgcache-1", self.hash_seed, str(fp), st.st_mtime_ns, st.st_size)).encode()
                ).hexdigest()
            except Exception:  # noqa: BLE001
                return orig_init_svg(self, use_svg_cache)
            f = svg_dir / f"{key}.pkl"
            if f.exists():
                try:
                    with open(f, "rb") as fh:
                        _svgm.SVG_HASH_TO_MOB_MAP[hv] = pickle.load(fh)
                    try:
                        os.utime(f)  # 记下最近一次用到（超出上限时先删最久没用的）
                    except OSError:
                        pass
                    return orig_init_svg(self, use_svg_cache)  # 走原版的缓存命中分支
                except Exception:  # noqa: BLE001
                    _svgm.SVG_HASH_TO_MOB_MAP.pop(hv, None)
            r = orig_init_svg(self, use_svg_cache)  # 原版：解析并存进内存缓存
            stored = _svgm.SVG_HASH_TO_MOB_MAP.get(hv)
            if stored is not None:
                try:
                    c = stored.copy()
                    for sm in c.get_family():
                        if hasattr(sm, "path_obj"):
                            sm.path_obj = None  # 只在创建时用过；去掉后文件小一半
                    svg_dir.mkdir(parents=True, exist_ok=True)
                    tmp = svg_dir / f".{key}.{os.getpid()}.tmp"
                    with open(tmp, "wb") as fh:
                        pickle.dump(c, fh, protocol=pickle.HIGHEST_PROTOCOL)
                    os.replace(tmp, f)
                except Exception:  # noqa: BLE001
                    pass
            return r

        _svgm.SVGMobject.init_svg_mobject = init_svg_mobject

    # ---- 7. 分段视频：跳过没有画面的段（-n 只渲染一部分动画时，范围外的段是空的，原版会在合并空段时报错） ----
    def combine_to_section_videos(self):
        import json

        self.finish_last_section()
        sections_index = []
        for section in self.sections:
            if section.video is not None and section.get_clean_partial_movie_files():
                self.combine_files(section.get_clean_partial_movie_files(), self.sections_output_dir / section.video)
                sections_index.append(section.get_dict(self.sections_output_dir))
        with (self.sections_output_dir / f"{self.output_name}.json").open("w") as file:
            json.dump(sections_index, file, indent=4)

    sfw.SceneFileWriter.combine_to_section_videos = combine_to_section_videos

    # ---- 7b. 拼接：照原版流复制，只补 H.265 的 hvc1 标记（原版拼接时会变回 hev1） -----------------------
    orig_combine = sfw.SceneFileWriter.combine_files

    def combine_files(self, input_files, output_file, create_gif=False, includes_sound=False):
        if create_gif or includes_sound or config.transparent:
            return orig_combine(self, input_files, output_file, create_gif, includes_sound)
        concat_files(input_files, output_file, list_path=self.partial_movie_directory / "partial_movie_file_list.txt")

    sfw.SceneFileWriter.combine_files = combine_files

    # ---- 8. 探测模式（prender 用）：记下每个 play 的时长和所在的段 ---------------------------------------
    probe_out = os.environ.get("FAST_PROBE_OUT")
    if probe_out:
        import atexit
        import json

        warmup()  # 先把内核载入，免得第一个动画的计时里混进加载时间

        record: dict = {"plays": []}
        orig_play = CairoRenderer.play

        from manim.scene.scene import Scene

        orig_utt = Scene.update_to_time

        def update_to_time(self, t):
            # 探测时每个动画只走到终态一次：量这一步（动画插值 + updater）要多久，当作每帧的插值成本
            import time as _t

            t0 = _t.perf_counter()
            orig_utt(self, t)
            d = _t.perf_counter() - t0
            r = self.renderer
            r._fr_probe_interp = max(getattr(r, "_fr_probe_interp", 0.0) or 0.0, d)

        Scene.update_to_time = update_to_time

        orig_scene_render2 = Scene.render

        def probe_scene_render(self, *a, **k):
            record["_last"] = _time.perf_counter()  # construct 开始
            return orig_scene_render2(self, *a, **k)

        Scene.render = probe_scene_render

        def play(self, scene, *args, **kwargs):
            idx = self.num_plays
            self._fr_probe_draw = None
            self._fr_probe_draw_total = 0.0
            self._fr_probe_interp = 0.0
            t_start = _time.perf_counter()
            gap = t_start - record.get("_last", t_start)  # 上一个动画结束到这个动画开始：construct 里建对象等
            orig_play(self, scene, *args, **kwargs)
            t_end = _time.perf_counter()
            record["_last"] = t_end
            secs = self.file_writer.sections
            record["plays"].append(
                {
                    "i": idx,
                    "dur": float(scene.duration),
                    "section": len(secs) - 1,
                    "name": secs[-1].name,
                    "frozen": bool(scene.is_current_animation_frozen_frame()),
                    "draw": self._fr_probe_draw,  # 画一帧的秒数（静止帧为 None）
                    "interp": self._fr_probe_interp,  # 走一步动画插值的秒数
                    "gap": gap,  # 这个动画之前 construct 里的代码（建对象、排公式）用的秒数
                    "skip": max(0.0, (t_end - t_start) - self._fr_probe_draw_total),  # 跳过这个动画的秒数
                }
            )

        def dump():
            record.pop("_last", None)
            record.update(fps=float(config.frame_rate), width=config.pixel_width, height=config.pixel_height)
            with open(probe_out, "w", encoding="utf8") as f:
                json.dump(record, f)

        CairoRenderer.play = play
        atexit.register(dump)

    _DONE = True
    return _INFO


# ----------------------------------------------------------------------------- 命令行
def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if argv and argv[0] == "parallel":
        import prender

        return prender.main(argv[1:])
    if argv and argv[0] == "slots":
        import slots

        busy = slots.status()
        print(f"{len(busy)}/{slots.n_slots()} 个渲染名额被占用  ({slots.slot_dir()})")
        for line in busy:
            print("  " + line)
        return 0
    if "--help" not in argv and "-h" not in argv:
        # 全机渲染名额：所有会话的渲染进程加起来不超过物理核数，多出来的排队（见 slots.py）
        import slots

        global _T_SLOT
        t_s = _time.time()
        slots.acquire(" ".join(a for a in argv if not a.startswith("C:"))[:200])
        _T_SLOT = (t_s, _time.time())
    info = enable()
    if info.get("enabled"):
        print(f"fastrender: {info['codec']} {info['options']}", file=sys.stderr)
    from manim.__main__ import main as manim_main

    sys.argv = [sys.argv[0], *argv]
    return manim_main()


if __name__ == "__main__":
    sys.exit(main())
