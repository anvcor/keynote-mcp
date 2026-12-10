"""prender：把一个 manim 场景拆给几个进程同时画，再无损拼成一个 mp4（4K60 出片用）。

Cairo 画图是单线程的，一个场景再怎么优化也只用得上一个核；把动画按编号切成几段，每段一个进程
（manim 自带的 -n 起,止），各自出片，最后流复制拼接，不重编码。

    python <本目录>\\fastrender.py parallel -j 4 -qk scenes.py MyScene [其它 manim 参数，如 -c xx.cfg --save_sections]

做法：
  1. 探测：先用 -s（只算不画）跑一遍，记下每个 play 的时长，顺便把 LaTeX 公式都编译好
     （缓存从项目原来的 Tex 目录复制一份起步，每个进程再各拿一份副本，免得互删临时文件）。
  2. 切段：按帧数把 play 分成 -j 份，让最大的一份尽量小；单个 play 不拆。
  3. 渲染：每份一个进程（fastrender 加速层），各用自己的临时媒体目录；编码器只在父进程里选一次，
     所有进程用同一个，拼接才能流复制。
  4. 拼接：各进程的整段 mp4 首尾相接成 media\\videos\\<文件名>\\<质量>\\<Scene>.mp4；--save_sections 时
     同一镜头被切成几截的，按顺序拼回一个分段视频，重算时长帧数，<Scene>.json 索引合并到 sections\\。
     成功后删掉临时目录（--keep 保留）。

限制：跳过的动画只算终态（manim -n 的做法，和 shots.py 的 SHOTS 一样），按 dt 积分的 updater
（每帧 rotate(dt) 这种）在切点之后的状态可能和整段渲染不同；按 ValueTracker / 绝对时间写的不受影响。
出片前可以用 --check：同时整段渲染一遍，逐帧比对两份结果。
"""
from __future__ import annotations

import configparser
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAST = HERE / "fastrender.py"

VALUE_OPTS = {
    "-c", "--config_file", "--media_dir", "-n", "--from_animation_number", "-o", "--output_file",
    "-r", "--resolution", "--fps", "--frame_rate", "-q", "--quality", "--format", "--renderer",
    "--log_dir", "--video_dir", "--images_dir", "--tex_dir", "-v", "--verbosity",
    "--background_color", "--max_files_cached", "--zero_pad", "--seed",
}
# 这几个由 prender 自己定：配置文件（合并后另写）、媒体目录、输出名、动画范围
TAKEN = {"-c": "config", "--config_file": "config", "--media_dir": "media_dir", "-o": "output",
         "--output_file": "output", "-n": "range", "--from_animation_number": "range"}
DROP_FLAGS = {"-p", "--preview", "-f", "--show_in_file_browser", "--disable_caching", "--flush_cache"}


def _split_args(argv):
    """manim 参数 → (选项列表, 场景文件, 场景名, 取出的选项值)。"""
    opts, pos, taken = [], [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        key, val = a, None
        if a.startswith("--") and "=" in a:
            key, val = a.split("=", 1)
        if key in VALUE_OPTS:
            if val is None:
                i += 1
                val = argv[i]
            if key in TAKEN:
                taken[TAKEN[key]] = val
            else:
                opts += [key, val]
        elif a.startswith("-") and len(a) > 1:
            if a not in DROP_FLAGS:
                opts.append(a)
        else:
            pos.append(a)
        i += 1
    if len(pos) != 2:
        sys.exit("prender: 需要恰好一个场景文件和一个场景名，例如  -qk scenes.py MyScene")
    return opts, pos[0], pos[1], taken


def _cfg_get(cfg_path, key):
    if not cfg_path:
        return None
    cp = configparser.ConfigParser()
    cp.read(cfg_path, encoding="utf8")
    return cp.get("CLI", key, fallback=None)


def _write_cfg(src_cfg, out_path, overrides):
    cp = configparser.ConfigParser()
    if src_cfg:
        cp.read(src_cfg, encoding="utf8")
    if not cp.has_section("CLI"):
        cp.add_section("CLI")
    for k, v in overrides.items():
        cp.set("CLI", k, v)
    with open(out_path, "w", encoding="utf8") as f:
        cp.write(f)


def _cost(p, fps):
    """估算一个 play 的渲染成本（毫秒）。探测时每个动画画了一帧并计时（draw，秒）；静止帧（wait）不用画，
    只有编码。照片页里一个大图推镜的动画一帧可能顶别的动画十几帧，只按帧数切会严重不均。"""
    frames = max(1.0, p["dur"] * fps)
    if p.get("frozen"):
        return frames * 1.0 + 50.0
    draw = p.get("draw")
    draw_ms = 30.0 if draw is None else 1000.0 * draw
    interp_ms = 1000.0 * (p.get("interp") or 0.0)
    return frames * (draw_ms + interp_ms + 6.0) + 50.0


STARTUP_MS = 3000.0  # 每个分进程启动 manim、加速层、导入场景的固定开销（实测 2–4 s）
# 并行时重走（Python 建对象、跳过动画）被拖慢得比渲染（搬 4K 帧、画图）少：12-08 实测 8–12 进程时重走约慢
# 2.2 倍、渲染约慢 3.3 倍，所以估算里重走打七折，靠后的进程才不会分得太轻
REPLAY_WEIGHT = 0.7


def _partition(plays, fps, n, by_section=False):
    """返回 ([(起, 止)], [估计毫秒])。每个分进程的成本 = 启动 + 重走它前面所有动画（探测时量的 construct
    建对象时间 + 跳过动画的时间）+ 渲染自己这一段；二分找“最慢的那个进程”的最小值。越靠后的进程要重走的
    越多，所以分到的画面越少；进程多到不划算时会少用几个（重走的代价比省下的渲染还大）。"""
    m = len(plays)
    gap = [1000.0 * float(p.get("gap") or 0.0) for p in plays]
    skip = [1000.0 * float(p.get("skip") or 0.0) for p in plays]
    work = [_cost(p, fps) + gap[i] for i, p in enumerate(plays)]
    replay = [0.0] * (m + 1)  # replay[a] = 从头重走到第 a 个动画之前的成本
    for i in range(m):
        replay[i + 1] = replay[i] + REPLAY_WEIGHT * (gap[i] + skip[i])

    def pack(cap):
        cuts, acc = [0], STARTUP_MS
        for i in range(m):
            if acc + work[i] > cap and i > cuts[-1]:
                cuts.append(i)
                acc = STARTUP_MS + replay[i]
            acc += work[i]
            if acc > cap:
                return None  # 单个动画加上它前面的重走就超了
        return cuts

    lo, hi = 0.0, STARTUP_MS + replay[m] + sum(work)
    for _ in range(60):
        mid = (lo + hi) / 2
        c = pack(mid)
        if c is not None and len(c) <= n:
            hi = mid
        else:
            lo = mid
    cuts = pack(hi) + [m]
    parts, loads = [], []
    for a, b in zip(cuts, cuts[1:]):
        if b > a:
            parts.append((plays[a]["i"], plays[b - 1]["i"]))
            loads.append(STARTUP_MS + replay[a] + sum(work[a:b]))
    return parts, loads


def _print_timeline(work, launched, parts):
    print("prender: 进程  范围       启动  名额  导入manim  导入场景  重走跳过  渲染  收尾  合计（秒）", flush=True)
    for k, (a, b) in enumerate(parts):
        f = work / f"w{k}.tl.json"
        if not f.exists():
            continue
        t = json.loads(f.read_text(encoding="utf8"))
        s0, s1 = t["slot"] if t.get("slot") and t["slot"][0] else (t["module"], t["module"])
        fr = t["first_render"] or t["exit"]
        re = t["render_end"] or fr
        row = [t["module"] - launched[k], s1 - s0, t["enabled"] - s1, (t["construct"] or t["enabled"]) - t["enabled"],
               fr - (t["construct"] or t["enabled"]), re - fr, t["exit"] - re, t["exit"] - launched[k]]
        print(f"prender: w{k:<3} [{a}-{b}]".ljust(22) + "  ".join(f"{v:7.1f}" for v in row), flush=True)


def _copy_tex(src: Path, dst: Path, atomic: bool = False) -> int:
    """把 src 里的 .svg / .tex 拷到 dst（已有的不覆盖）。src 可能正被别的进程改，读不到的跳过。
    atomic=True 时先写临时名再 os.replace，别的进程不会读到写了一半的文件。返回拷了几个。"""
    dst.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        return 0
    n = 0
    for p in list(src.iterdir()):
        if p.suffix not in (".svg", ".tex") or (dst / p.name).exists():
            continue
        try:
            if atomic:
                tmp = dst / f".{p.name}.{os.getpid()}.tmp"
                shutil.copy2(p, tmp)
                os.replace(tmp, dst / p.name)
            else:
                shutil.copy2(p, dst / p.name)
            n += 1
        except OSError:
            pass
    return n


_JOB = None  # Windows 作业对象：父进程一退出（包括被强制结束），作业里的分进程跟着结束


def _kill_with_parent(proc) -> None:
    """把分进程放进一个“关闭即结束”的作业对象（JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE）。父进程无论怎么退出
    （Ctrl+C、关窗口、被任务管理器 / Stop-Process 结束），系统关掉作业句柄时都会结束里面的进程，不会留下
    还占着渲染名额的孤儿。非 Windows 或设置失败时什么都不做（下面的 finally 仍会在正常异常时结束它们）。"""
    global _JOB
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if _JOB is None:
            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class IOC(ctypes.Structure):
                _fields_ = [(n, ctypes.c_uint64) for n in ("R", "W", "O", "RB", "WB", "OB")]

            class EXT(ctypes.Structure):
                _fields_ = [("Basic", BASIC), ("Io", IOC), ("ProcessMemoryLimit", ctypes.c_size_t),
                            ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                            ("PeakJobMemoryUsed", ctypes.c_size_t)]

            k32.CreateJobObjectW.restype = wintypes.HANDLE
            job = k32.CreateJobObjectW(None, None)
            if not job:
                return
            info = EXT()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info)):
                return
            _JOB = job
        k32.AssignProcessToJobObject(wintypes.HANDLE(_JOB), wintypes.HANDLE(int(proc._handle)))
    except Exception:  # noqa: BLE001
        pass


def _stop_all(procs) -> None:
    """结束还在跑的分进程（先请求结束，3 秒后强制）。"""
    alive = [p for p, *_ in procs if p.poll() is None]
    for p in alive:
        try:
            p.terminate()
        except OSError:
            pass
    t = time.time()
    for p in alive:
        try:
            p.wait(timeout=max(0.1, 3 - (time.time() - t)))
        except subprocess.TimeoutExpired:
            try:
                p.kill()
            except OSError:
                pass


def _find_video(root: Path, scene: str, out_name: str | None):
    name = (out_name or scene)
    name = name if name.endswith(".mp4") else name + ".mp4"
    hits = [p for p in root.rglob(name) if "partial_movie_files" not in p.parts and "sections" not in p.parts]
    if len(hits) != 1:
        raise RuntimeError(f"在 {root} 下找 {name}：{hits}")
    return hits[0]


def _frames(path):
    import av

    with av.open(str(path)) as c:
        s = c.streams.video[0]
        return sum(1 for _ in c.demux(s) if _.dts is not None)


def main(argv):
    import argparse

    ap = argparse.ArgumentParser(prog="fastrender.py parallel", add_help=True)
    ap.add_argument("-j", "--jobs", type=int, default=0, help="进程数，默认 = 物理核数（逻辑核数 / 2）")
    ap.add_argument("--keep", action="store_true", help="保留临时目录")
    ap.add_argument("--threads", type=int, default=0, help="每个进程的 numba 线程数，默认 2 × 逻辑核数 / 进程数")
    ap.add_argument("--check", action="store_true", help="另外整段渲染一遍，逐帧比对（慢，验证用）")
    ap.add_argument("--timeline", action="store_true", help="打印每个进程的时间构成（启动 / 导入 / 重走 / 渲染 / 收尾）")
    known, rest = ap.parse_known_args(argv)
    opts, scene_file, scene, taken = _split_args(rest)

    py = sys.executable
    ncpu = os.cpu_count() or 8
    jobs = known.jobs or max(2, ncpu // 2)  # 默认 = 物理核数（8 核 16 线程的笔记本上 8 进程最快，12 不更快）
    user_cfg = taken.get("config")
    out_name = taken.get("output")
    if "range" in taken:
        sys.exit("prender: 不支持 -n（它自己按 -n 切段）")
    media = Path(taken.get("media_dir") or _cfg_get(user_cfg, "media_dir") or "media").resolve()
    save_sections = "--save_sections" in opts
    # 每次运行一个自己的临时目录（带进程号）：几个会话同时并行渲染同一个场景也不会互删
    work = media / "_parallel" / f"{scene}_{os.getpid()}"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    # 编码器在这里选一次
    sys.path.insert(0, str(HERE))
    import fastrender

    tw = fastrender.warmup()
    if tw > 2:
        print(f"prender: numba 内核编译 {tw:.1f} s（只在改过 fastrender.py 后发生）", flush=True)
    codec, _ = fastrender._pick_codec()
    codec_env = {"h264_nvenc": "nvenc", "hevc_nvenc": "hevc", "libx265": "x265"}.get(codec, "x264")
    print(f"prender: {scene}  {jobs} 个进程  编码 {codec}", flush=True)

    # ---- 1. 探测 ----
    # LaTeX 缓存：先从项目原来的 Tex 目录复制一份（免得从头编译），探测时补全；各进程再各拿一份副本
    # （manim 读缓存公式时会在 Tex 目录里写临时 svg 再删，几个进程共用一个目录会互相撞上）。
    user_tex = _cfg_get(user_cfg, "tex_dir") or "{media_dir}/Tex"
    user_tex = Path(user_tex.replace("{media_dir}", str(media))).resolve()
    # 本次运行私有的 LaTeX 缓存：从项目原来的 Tex 目录、上次并行留下的种子各拷一份 .svg/.tex 起步（别的会话
    # 可能正在往项目 Tex 目录里写临时文件，拷的时候碰到正被删的就跳过）；跑完把新编译的公式回填到种子目录。
    tex_dir = work / "Tex"
    seed_dir = media / "_parallel" / "_tex" / user_tex.name
    n_seed = _copy_tex(user_tex, tex_dir) + _copy_tex(seed_dir, tex_dir)
    cfg = work / "probe.cfg"
    _write_cfg(user_cfg, cfg, {"tex_dir": tex_dir.as_posix()})
    probe_json = work / "probe.json"
    env = dict(os.environ, FAST_PROBE_OUT=str(probe_json), FAST_CODEC=codec_env)
    t0 = time.time()
    cmd = [py, str(FAST), "render", *opts, "-s", "--disable_caching", "-c", str(cfg),
           "--media_dir", str(work / "probe"), scene_file, scene]
    with open(work / "probe.log", "w", encoding="utf8") as log:
        r = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
    if r.returncode or not probe_json.exists():
        sys.exit(f"prender: 探测失败，见 {work / 'probe.log'}")
    probe = json.loads(probe_json.read_text(encoding="utf8"))
    plays = probe["plays"]
    # 不再只在镜号边界切（-s 探测时 manim 根本不记分段）：镜头被切开时，合并阶段把同一镜头的几截拼回去
    import slots

    n_slots = slots.n_slots()
    if 0 < n_slots < jobs:
        print(f"prender: 全机渲染名额只有 {n_slots} 个（FAST_SLOTS），按 {n_slots} 份切；多开的进程只会排队", flush=True)
        jobs = n_slots
    parts, loads = _partition(plays, probe["fps"], jobs, False)
    if len(parts) < jobs:
        print(f"prender: 只切成 {len(parts)} 份：再多的进程，重走前面动画的代价比省下的渲染还大", flush=True)
    print(f"prender: 探测 {time.time() - t0:.1f} s，{len(plays)} 个动画，"
          f"{sum(p['dur'] for p in plays):.1f} s 画面，切成 {len(parts)} 份："
          + "  ".join(f"[{a}-{b}] ~{l / 1000:.0f}s" for (a, b), l in zip(parts, loads)), flush=True)
    heavy = max(_cost(p, probe["fps"]) for p in plays)
    if heavy > 0.5 * max(loads):
        hp = max(plays, key=lambda p: _cost(p, probe["fps"]))
        print(f"prender: 注意：第 {hp['i']} 个动画单个就估计要 ~{heavy / 1000:.0f} s（单个动画不能拆），"
              f"进程再多也快不过它；这种场景单进程 render 往往更快", flush=True)

    # ---- 2. 并行渲染 ----
    threads = str(known.threads or max(2, (2 * ncpu) // len(parts)))
    # 进程多时每个进程只同时编一个动画（NVENC 路数 = 进程数 × 同时编码数，显存只有 6 GB）
    # 分进程里的线程池空闲时不忙等（OpenMP 默认会空转一阵），numpy 的 BLAS 用单线程：几个进程一起跑时
    # 少抢一点 CPU（12-08 实测 8 进程 46.1 → 44.5 s）
    wenv = dict(os.environ, FAST_CODEC=codec_env, FAST_CODEC_OK=codec, NUMBA_NUM_THREADS=threads,
                FAST_X264_THREADS=threads, FAST_INFLIGHT="2" if len(parts) <= 6 else "1")
    wenv.setdefault("OMP_WAIT_POLICY", "PASSIVE")
    wenv.setdefault("OPENBLAS_NUM_THREADS", "1")
    wenv.pop("FAST_PROBE_OUT", None)
    procs = []
    launched = []
    t1 = time.time()
    for k, (a, b) in enumerate(parts):
        wdir = work / f"w{k}"
        wtex = work / f"tex{k}"
        _copy_tex(tex_dir, wtex)
        wcfg = work / f"w{k}.cfg"
        _write_cfg(user_cfg, wcfg, {"tex_dir": wtex.as_posix()})
        cmd = [py, str(FAST), "render", *opts, "--disable_caching", "-c", str(wcfg), "-n", f"{a},{b}",
               "--media_dir", str(wdir), scene_file, scene]
        if out_name:
            cmd[cmd.index("--media_dir"):cmd.index("--media_dir")] = ["-o", out_name]
        log = open(work / f"w{k}.log", "w", encoding="utf8")
        e = dict(wenv, FAST_TIMELINE_OUT=str(work / f"w{k}.tl.json"))
        launched.append(time.time())
        p = subprocess.Popen(cmd, env=e, stdout=log, stderr=subprocess.STDOUT)
        _kill_with_parent(p)
        procs.append((p, log, wdir))
    failed, done = [], {}
    ok = False
    try:
        while len(done) < len(procs):
            for k, (p, log, _) in enumerate(procs):
                if k not in done and p.poll() is not None:
                    done[k] = time.time() - t1
                    log.close()
                    if p.returncode:
                        failed.append(k)
            if failed:
                break  # 一个失败就不必等其余的画完
            time.sleep(0.2)
        ok = not failed
    finally:
        if not ok:  # 失败、Ctrl+C 或别的异常：其余分进程一起结束，放出渲染名额
            _stop_all(procs)
            for k, (p, log, _) in enumerate(procs):
                if not log.closed:
                    log.close()
    if failed:
        sys.exit(f"prender: 进程 {failed} 失败（其余进程已结束），见 {work}\\w<k>.log")
    print(f"prender: 渲染 {time.time() - t1:.1f} s（各进程 " + " ".join(f"{done[k]:.0f}" for k in range(len(procs)))
          + " s）", flush=True)
    if known.timeline:
        _print_timeline(work, launched, parts)

    # ---- 3. 拼接 ----
    pieces = [_find_video(wdir, scene, out_name) for _, _, wdir in procs]
    rel = pieces[0].relative_to(procs[0][2])  # videos/<文件名>/<质量>/<Scene>.mp4
    final = media / rel
    final.parent.mkdir(parents=True, exist_ok=True)
    fastrender.concat_files(pieces, final, list_path=work / "concat.txt")
    n_final = _frames(final)
    n_parts = sum(_frames(p) for p in pieces)
    if n_final != n_parts:
        sys.exit(f"prender: 拼接后 {n_final} 帧，各段合计 {n_parts} 帧，不一致")

    if save_sections:
        # 切点可以落在镜头中间：同一个镜头（同名分段文件）在几个进程里各有一截，按进程顺序拼起来，
        # 再重算时长、帧数。
        from manim import get_video_metadata

        sec_out = final.parent / "sections"
        sec_out.mkdir(exist_ok=True)
        order, entries, chunks = [], {}, {}
        for piece in pieces:
            sdir = piece.parent / "sections"
            js = sdir / f"{piece.stem}.json"
            if not js.exists():
                continue
            for entry in json.loads(js.read_text(encoding="utf8")):
                v = entry["video"]
                if v not in entries:
                    order.append(v)
                    entries[v] = entry
                    chunks[v] = []
                chunks[v].append(sdir / v)
        index = []
        for v in order:
            target = sec_out / v
            if len(chunks[v]) == 1:
                shutil.copy2(chunks[v][0], target)
            else:
                fastrender.concat_files(chunks[v], target)
            entry = dict(entries[v])
            entry.update(get_video_metadata(target))
            index.append(entry)
        (sec_out / f"{final.stem}.json").write_text(json.dumps(index, indent=4), encoding="utf8")
        split = [v for v in order if len(chunks[v]) > 1]
        print(f"prender: 分段视频 {len(order)} 个" + (f"（{len(split)} 个跨进程，已拼接）" if split else ""), flush=True)

    total = time.time() - t0
    print(f"prender: 完成 {final}  {n_final} 帧，共 {total:.1f} s", flush=True)

    if known.check:
        _check(py, opts, cfg, scene_file, scene, out_name, final, work, codec_env)
    _copy_tex(tex_dir, seed_dir, atomic=True)  # 新编译的公式留给下次（原子替换，几个会话同时回填也安全）
    if not known.keep and not known.check:
        shutil.rmtree(work, ignore_errors=True)
    return 0


def _check(py, opts, cfg, scene_file, scene, out_name, final, work, codec_env):
    """整段再渲染一遍（同一编码器），逐帧解码比对。"""
    import av
    import numpy as np

    sdir = work / "serial"
    cmd = [py, str(FAST), "render", *opts, "--disable_caching", "-c", str(cfg), "--media_dir", str(sdir),
           scene_file, scene]
    t = time.time()
    with open(work / "serial.log", "w", encoding="utf8") as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True,
                       env=dict(os.environ, FAST_CODEC=codec_env))
    serial = _find_video(sdir, scene, out_name)
    print(f"prender --check: 整段渲染 {time.time() - t:.1f} s", flush=True)

    def packets(path):
        with av.open(str(path)) as c:
            s = c.streams.video[0]
            return [bytes(p) for p in c.demux(s) if p.dts is not None]

    sec_a, sec_b = final.parent / "sections", serial.parent / "sections"
    if sec_b.exists():
        names = sorted(p.name for p in sec_b.glob("*.mp4"))
        same = [n for n in names if (sec_a / n).exists() and packets(sec_a / n) == packets(sec_b / n)]
        print(f"prender --check: 分段视频 {len(same)}/{len(names)} 个和整段渲染逐字节相同"
              + ("" if len(same) == len(names) else f"，不同：{sorted(set(names) - set(same))}"), flush=True)

    pa, pb = packets(final), packets(serial)
    if len(pa) == len(pb) and all(x == y for x, y in zip(pa, pb)):
        print(f"prender --check: {len(pa)} 帧，压缩后的数据逐字节相同", flush=True)
        return
    print("prender --check: 压缩数据有差别，逐帧解码比对……", flush=True)
    worst, n, bad = 0, 0, 0
    with av.open(str(final)) as a, av.open(str(serial)) as b:
        for fa, fb in zip(a.decode(video=0), b.decode(video=0)):
            x = fa.to_ndarray(format="gray").astype(np.int16)
            y = fb.to_ndarray(format="gray").astype(np.int16)
            d = int(np.abs(x - y).max())
            worst = max(worst, d)
            bad += d > 8
            n += 1
    print(f"prender --check: {n} 帧，亮度最大差 {worst}/255，差 > 8 的帧 {bad}", flush=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
