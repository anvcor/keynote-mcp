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


def _partition(plays, fps, n, by_section):
    """返回 [(起, 止)]（play 编号，含两端），各份估算成本尽量相等，只在允许的边界切。"""
    w = [_cost(p, fps) for p in plays]
    allowed = [0]
    for k in range(1, len(plays)):
        if not by_section or plays[k]["section"] != plays[k - 1]["section"]:
            allowed.append(k)
    # 不可再分的块（两个允许切点之间的 play）
    blocks = [(a, b, sum(w[a:b])) for a, b in zip(allowed, allowed[1:] + [len(plays)])]

    def pack(cap):
        cuts, acc = [0], 0.0
        for a, b, bw in blocks:
            if acc > 0 and acc + bw > cap:
                cuts.append(a)
                acc = 0.0
            acc += bw
        return cuts

    # 二分找“最大一份的帧数”的最小值，使份数不超过 n
    lo, hi = max(bw for _, _, bw in blocks), sum(w)
    for _ in range(50):
        mid = (lo + hi) / 2
        if len(pack(mid)) <= n:
            hi = mid
        else:
            lo = mid
    cuts = pack(hi) + [len(plays)]
    parts = [(plays[a]["i"], plays[b - 1]["i"]) for a, b in zip(cuts, cuts[1:]) if b > a]
    loads = [sum(w[a:b]) for a, b in zip(cuts, cuts[1:]) if b > a]
    return parts, loads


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
    ap.add_argument("-j", "--jobs", type=int, default=0, help="进程数，默认 = 物理核数 / 2（至少 2）")
    ap.add_argument("--keep", action="store_true", help="保留临时目录")
    ap.add_argument("--threads", type=int, default=0, help="每个进程的 numba 线程数，默认 2 × 逻辑核数 / 进程数")
    ap.add_argument("--check", action="store_true", help="另外整段渲染一遍，逐帧比对（慢，验证用）")
    known, rest = ap.parse_known_args(argv)
    opts, scene_file, scene, taken = _split_args(rest)

    py = sys.executable
    ncpu = os.cpu_count() or 8
    jobs = known.jobs or max(2, ncpu // 4)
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
    parts, loads = _partition(plays, probe["fps"], jobs, False)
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
    wenv = dict(os.environ, FAST_CODEC=codec_env, NUMBA_NUM_THREADS=threads, FAST_X264_THREADS=threads,
                FAST_INFLIGHT="2" if len(parts) <= 6 else "1")
    wenv.pop("FAST_PROBE_OUT", None)
    procs = []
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
        procs.append((subprocess.Popen(cmd, env=wenv, stdout=log, stderr=subprocess.STDOUT), log, wdir))
    failed, done = [], {}
    while len(done) < len(procs):
        for k, (p, log, _) in enumerate(procs):
            if k not in done and p.poll() is not None:
                done[k] = time.time() - t1
                log.close()
                if p.returncode:
                    failed.append(k)
        time.sleep(0.2)
    if failed:
        sys.exit(f"prender: 进程 {failed} 失败，见 {work}\\w<k>.log")
    print(f"prender: 渲染 {time.time() - t1:.1f} s（各进程 " + " ".join(f"{done[k]:.0f}" for k in range(len(procs)))
          + " s）", flush=True)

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
