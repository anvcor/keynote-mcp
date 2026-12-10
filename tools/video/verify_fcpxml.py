# -*- coding: utf-8 -*-
r"""用别的读取器交叉核对生成的 FCPXML：OpenTimelineIO 和 FilmCraft（无界面 filmcraft-cli）。

来历：《光学设计方法史》`animation\对时\verify_fcpxml.py`（2026-12-10）。原脚本从 make_fcpxml 取片段表、写死了 FilmCraft 的位置和 60 fps；
这里改成用同目录的 fcpxml.py 解析，帧率读每个文件自己的序列格式，FilmCraft 的位置用 --cli 或环境变量 FILMCRAFT_CLI 给。

  OpenTimelineIO（单独一个 venv，装 opentimelineio + otio-fcpx-xml-adapter；那一期是 E:\claude_cache\otio_venv）：
    <otio venv>\Scripts\python.exe -X utf8 verify_fcpxml.py otio <file.fcpxml> [...]

  FilmCraft（开源剪辑软件，读写 FCPXML 1.9–1.11；帧比对要 PyAV + Pillow）：
    python -X utf8 verify_fcpxml.py filmcraft <file.fcpxml> [--save-as <p.fcproj>] [--frames t1,t2,...] [--cli <filmcraft-cli.exe>]
      导入到一个新工程，逐个片段（轨、起点帧、长度、源入点）对 fcpxml.load_placements()；--frames 给的时间线秒数各渲一张
      1/4 尺寸的图，和从媒体文件解出的源帧比（平均差 < 6/255 算 OK）。--save-as 顺手存成 FilmCraft 工程。

两个读取器已知的毛病（那一期查过的，不是文件的问题）：
  * OTIO 的 fcpx 适配器把 “245/60s” 按 int(float(245)/60*60) 截断成 244 帧，所以有几个片段长度 / 入点在 OTIO 里短 1 帧；位置全对。
  * 混有 25 / 29.97 / 30 fps 实拍的时间线（预告片），适配器按整数帧率（29.97 当 29）算位置，片段次序会排错；
    这种文件 OTIO 只核对每条轨的片段齐全，位置以 FilmCraft 和 fcpxml.py check 为准。
临时工程和渲染图放在 VERIFY_WORK（默认 E:\claude_cache\filmcraft_verify）。
"""
import json
import os
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fcpxml as M  # noqa: E402

FC_CLI = Path(os.environ.get("FILMCRAFT_CLI",
                             r"E:\FilmCraft\0.21.1\filmcraft-0.21.1-windows-x64-portable\filmcraft-cli.exe"))
TICKS = 254016000000
WORK = Path(os.environ.get("VERIFY_WORK", r"E:\claude_cache\filmcraft_verify"))      # throw-away projects and test renders


def lane_key(lane):
    return f"V{lane + 1}" if lane >= 0 else f"A{-lane}"


def mine(path, with_transitions=False):
    pl, markers, seq = M.load_placements(path)
    clips = [p for p in pl if p["tag"] == "asset-clip"]
    if with_transitions:
        return clips, markers, seq, [p for p in pl if p["tag"] == "transition"]
    return clips, markers, seq


# ----------------------------------------------------------------------------- OTIO
def check_otio(files):
    import opentimelineio as otio
    import xml.etree.ElementTree as ET
    print(f"OpenTimelineIO {otio.__version__}")
    ok = True
    for f in files:
        fps = M.sequence_info(f)["fps"]
        clips, markers, seq = mine(f)
        res = otio.adapters.read_from_file(str(f), adapter_name="fcpx_xml")
        tls = [res] if isinstance(res, otio.schema.Timeline) else list(res)
        assert len(tls) == 1, f"{f.name}: {len(tls)} timelines"
        tl = tls[0]
        got = []
        n_markers = 0
        for tr in tl.tracks:
            lane = int(tr.name)
            for ch in tr:
                n_markers += len(ch.markers)
                if isinstance(ch, otio.schema.Gap):
                    continue
                r = tr.range_of_child(ch)
                got.append((lane, round(r.start_time.to_frames(fps)), round(r.duration.to_frames(fps)),
                            round(ch.source_range.start_time.to_seconds() * fps)))
        want = sorted((p["lane"], p["abs"], p["frames"], round(p["start"] * fps)) for p in clips)

        # the adapter converts "N/60s" with int(float(N)/60*60), which truncates e.g. 245/60*60 = 244.999… to 244
        def trunc(n):
            return int(float(n) / fps * fps)
        want_tr = sorted((p["lane"], p["abs"], trunc(p["frames"]), trunc(round(p["start"] * fps))) for p in clips)
        got.sort()
        per_lane = {}
        for g in got:
            per_lane[lane_key(g[0])] = per_lane.get(lane_key(g[0]), 0) + 1
        n_trunc = sum(1 for a, b in zip(got, want) if a != b)
        dur = round(tl.duration().to_frames(fps))
        rates = {fm.get("frameDuration") for fm in ET.parse(f).getroot().iter("format")}
        if len(rates) > 1:
            # the adapter computes every clip in int(fps) of its own asset (29.97 -> 29), so positions of a
            # mixed-rate timeline are not comparable; check that it reads the same clips per track in order
            names_got = {}
            for tr in tl.tracks:
                names_got.setdefault(lane_key(int(tr.name)), []).extend(
                    ch.name for ch in tr if not isinstance(ch, otio.schema.Gap))
            names_want = {}
            for p in sorted(clips, key=lambda p: (p["lane"], p["abs"])):
                names_want.setdefault(lane_key(p["lane"]), []).append(p["name"])
            same_set = {k: sorted(v) for k, v in names_got.items()} == {k: sorted(v) for k, v in names_want.items()}
            moved = sum(1 for k in names_want for a, b in zip(names_got.get(k, []), names_want[k]) if a != b)
            good = same_set and n_markers == len(markers)
            ok &= good
            print(f"  {f.name:22s} {'OK ' if good else 'BAD'} clips {len(got)} {per_lane}  markers {n_markers}  "
                  f"(mixed frame rates {sorted(rates)}: the adapter uses int(fps), 29.97 -> 29, so positions are not "
                  f"compared; same clips per track: {'yes' if same_set else 'NO'}; "
                  f"{moved} clip(s) out of order in OTIO because of that rounding)")
            continue
        good = (got == want or got == want_tr) and n_markers == len(markers) and dur == seq
        ok &= good
        print(f"  {f.name:22s} {'OK ' if good else 'BAD'} clips {len(got)} {per_lane}  markers {n_markers}  "
              f"duration {dur} f = {dur / fps:.3f} s"
              + (f"  (positions all exact; {n_trunc} lengths/in-points 1 f short = adapter float truncation)"
                 if good and n_trunc else ""))
        if not good:
            gs, ws = set(got), set(want_tr)
            print("     missing", sorted(ws - gs)[:6], "\n     extra", sorted(gs - ws)[:6])
    return ok


# ----------------------------------------------------------------------------- FilmCraft
def fc(args, project=None, save_as=None, stdin_script=None):
    if not FC_CLI.exists():
        raise SystemExit(f"filmcraft-cli not found: {FC_CLI} (set FILMCRAFT_CLI or pass --cli)")
    cmd = [str(FC_CLI), "--compact"]
    if project:
        cmd += ["--project", str(project)]
    if save_as:
        cmd += ["--save-as", str(save_as)]
    cmd += args
    r = subprocess.run(cmd, capture_output=True, input=stdin_script, text=True, encoding="utf-8", errors="replace")
    return r


def check_filmcraft(path, save_as, frames):
    path = Path(path)
    fps = M.sequence_info(path)["fps"]
    clips, markers, seq, trans = mine(path, with_transitions=True)
    tmp = WORK / path.stem
    tmp.mkdir(parents=True, exist_ok=True)
    proj = Path(save_as) if save_as else tmp / f"{path.stem}.fcproj"
    script = "\n".join(json.dumps(x, ensure_ascii=False) for x in [
        {"id": "file.newProject", "params": {"name": path.stem}},
        {"id": "file.import", "params": {"paths": [str(path)]}},
    ]) + "\n"
    r = fc(["run", "-"], save_as=proj, stdin_script=script)
    lines = [json.loads(x) for x in r.stdout.splitlines() if x.strip().startswith("{")]
    imp = [x for x in lines if x.get("id") == "file.import"]
    if r.returncode or not imp or not imp[0].get("ok"):
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit(f"FilmCraft import failed for {path.name}")
    doc = imp[0]["result"]["documents"][0]
    print(f"  FilmCraft import {path.name}: format {doc['format']}, linked media {doc['linkedMedia']}, "
          f"offline {len(doc['offlineMedia'])}, report {doc['report'][:5]}, errors {imp[0]['result']['errors'][:5]}")
    r = fc(["inspect", "sequence"], project=proj)
    s = json.loads(r.stdout)
    tracks = {}
    got_v, got_a_groups, n_linked = [], [], 0
    for k, tr in enumerate(s["video"], 1):
        tracks[f"V{k}"] = (tr["name"], len(tr["items"]))
        for it in tr["items"]:
            got_v.append((k - 1, it["startFrame"], it["durationFrames"], Fraction(it["sourceIn"], TICKS)))
    for k, tr in enumerate(s["audio"], 1):
        tracks[f"A{k}"] = (tr["name"], len(tr["items"]))
        grp = []
        for it in tr["items"]:
            if it.get("link") is not None:        # audio half of a V1 clip (FCPXML: the clip's own audio)
                n_linked += 1
                continue
            grp.append((it["startFrame"], it["durationFrames"], Fraction(it["sourceIn"], TICKS)))
        if grp:
            got_a_groups.append(sorted(grp))
    want_v = sorted((p["lane"], p["abs"], p["frames"], p["start"]) for p in clips if p["lane"] >= 0)
    lanes = sorted({p["lane"] for p in clips if p["lane"] < 0}, reverse=True)
    want_a_groups = [sorted((p["abs"], p["frames"], p["start"]) for p in clips if p["lane"] == l) for l in lanes]
    got_v.sort()

    # sourceIn ticks are exact for media at the sequence rate; allow < 1/2 frame for other rates
    def close(a, b):
        return a[:-1] == b[:-1] and abs(a[-1] - b[-1]) < Fraction(1, 2 * fps)

    def same(xs, ys):
        return len(xs) == len(ys) and all(close(a, b) for a, b in zip(xs, ys))

    good_v = same(got_v, want_v)
    good_a = len(got_a_groups) == len(want_a_groups) and all(same(g, w) for g, w in zip(got_a_groups, want_a_groups))
    n_spine_audio = sum(1 for p in clips if p["lane"] == 0 and p["asset"].get("hasAudio") == "1")
    good = good_v and good_a and n_linked == n_spine_audio
    good &= s["durationFrames"] == seq and len(s["markers"]) == len(markers)
    n_trans = sum(len(tr.get("transitions", [])) for tr in s["video"])
    st = s["settings"]
    print(f"  sequence {s['name']}: {st['width']}x{st['height']} @ {st['frame_rate']['num']}/{st['frame_rate']['den']}, "
          f"{s['durationFrames']} f = {s['durationFrames'] / fps:.3f} s, tracks {tracks}, markers "
          f"{[(m['start'] // (TICKS // fps), m['name']) for m in s['markers']]}")
    print(f"  clip positions vs FCPXML: {'OK' if good else 'MISMATCH'} (video {len(got_v)}, audio "
          f"{sum(map(len, got_a_groups))} on {len(got_a_groups)} track(s) + {n_linked} linked clip audio, "
          f"transitions {n_trans})")
    if not good_v:
        for a, b in zip(got_v, want_v):
            if not close(a, b):
                print("     video: filmcraft", a, " fcpxml", b)
                break
    if not good_a:
        print("     audio groups: filmcraft", got_a_groups[:3])
        print("     audio groups: fcpxml   ", want_a_groups[:3])
    # frame renders
    if frames:
        compare_frames(proj, clips, frames, tmp, trans, fps, M.sequence_info(path))
    return good, proj


def media_frame(src, t_media):
    """PIL image of the source frame shown at media time t_media."""
    import av
    with av.open(str(src)) as c:
        st = c.streams.video[0]
        target = int(round(t_media / st.time_base))
        c.seek(max(0, target - int(2 / st.time_base)), stream=st, backward=True, any_frame=False)
        best = None
        for fr in c.decode(st):
            if fr.pts is None:
                continue
            if fr.pts <= target + 1:
                best = fr
            if fr.pts >= target:
                break
        return best.to_image().convert("RGB")


def expected_frame(p, f, fps, size):
    """What clip p should show at timeline frame f, as a 480x270 float array (applies timeMap, fit + transform)."""
    import numpy as np
    local = p["start"] + Fraction(f - p["abs"], fps)
    if p["name"].endswith("+1f"):
        t_media = p["start"]
    elif p.get("timemap"):
        pts = p["timemap"]
        t_media = pts[-1][1]
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
            if t0 <= local <= t1:
                t_media = v0 + (v1 - v0) * ((local - t0) / (t1 - t0) if t1 != t0 else 0)
                break
    else:
        t_media = local
    img = media_frame(p["src"], t_media)
    w, h = img.size
    W, H = size
    k = min(W / w, H / h)                                    # 'fit' conform
    s = p.get("scale", [1, 1])[0]
    px, py = p.get("position", [0, 0])
    tx, ty = px * H / 100, -py * H / 100                     # % of frame height, +y up -> pixels, +y down
    u0 = w / 2 + (0 - W / 2 - tx) / (k * s)
    v0 = h / 2 + (0 - H / 2 - ty) / (k * s)
    u1 = w / 2 + (W - W / 2 - tx) / (k * s)
    v1 = h / 2 + (H - H / 2 - ty) / (k * s)
    out = img.crop((round(u0), round(v0), round(u1), round(v1))).resize((480, 270))
    return np.asarray(out, dtype=np.float32), t_media


def compare_frames(proj, clips, frames, tmp, trans, fps, si):
    import numpy as np
    from PIL import Image
    size = (si["width"], si["height"])
    v1 = sorted((p for p in clips if p["lane"] >= 0), key=lambda p: (p["lane"], p["abs"]))
    for t in frames:
        f = round(Fraction(t) * fps)
        hit = [p for p in v1 if p["abs"] <= f < p["abs"] + p["frames"]]
        if not hit:
            print(f"   t={float(t):.3f}: no clip")
            continue
        p = hit[-1]
        out = tmp / f"render_{f}.png"
        r = fc(["render", "--seconds", f"{f / fps:.6f}", "--out", str(out), "--scale", "0.25"], project=proj)
        if r.returncode or not out.exists():
            print(f"   t={float(t):.3f}: render failed: {r.stderr[-500:]}")
            continue
        img = np.asarray(Image.open(out).convert("RGB").resize((480, 270)), dtype=np.float32)
        ref, t_media = expected_frame(p, f, fps, size)
        diff = float(np.abs(img - ref).mean())
        # contrast: the previous V1 clip from another file, one second before its end
        k = v1.index(p)
        other = (next((q for q in reversed(v1[:k]) if q["src"] != p["src"]), None)
                 or next((q for q in v1[k + 1:] if q["src"] != p["src"]), None))
        cdiff = None
        if other is not None:
            ref2, _ = expected_frame(other, other["abs"] + max(0, other["frames"] - fps), fps, size)
            cdiff = float(np.abs(img - ref2).mean())
        in_tr = any(q["abs"] <= f < q["abs"] + q["frames"] for q in trans)
        tags = " ".join(x for x in ["timeMap" if p.get("timemap") else "", "transform" if p.get("scale") else "",
                                    "in transition" if in_tr else ""] if x)
        print(f"   t={f / fps:9.3f}s (frame {f:6d}) -> {p['name'][:30]:30s} media t={float(t_media):8.3f}s "
              f"{tags:19s} |render - expected| = {diff:5.2f}/255 {'OK   ' if diff < 6 else ('fade ' if in_tr else 'CHECK')}"
              + (f" (vs neighbouring shot {cdiff:5.2f})" if cdiff is not None else "") + f"  [{out.name}]")


def main(argv):
    global FC_CLI
    if not argv:
        raise SystemExit(__doc__)
    if "--cli" in argv:
        i = argv.index("--cli")
        FC_CLI = Path(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    mode, rest = argv[0], argv[1:]
    if mode == "otio":
        if not rest:
            raise SystemExit("give the .fcpxml file(s)")
        files = [Path(x) for x in rest]
        raise SystemExit(0 if check_otio(files) else 1)
    if mode == "filmcraft":
        path = Path(rest[0])
        save_as = None
        frames = []
        i = 1
        while i < len(rest):
            if rest[i] == "--save-as":
                save_as = rest[i + 1]
                i += 2
            elif rest[i] == "--frames":
                frames = [Fraction(x) for x in rest[i + 1].split(",") if x]
                i += 2
            else:
                raise SystemExit(f"unknown arg {rest[i]}")
        good, proj = check_filmcraft(path, save_as, frames)
        print(f"  project: {proj}")
        raise SystemExit(0 if good else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
