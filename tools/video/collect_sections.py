# -*- coding: utf-8 -*-
r"""4K60 交付：把一章的 manim 分段视频（--save_sections 出的每镜一个 mp4）按镜头表的次序收进一个文件夹，
文件名 NNN_<镜号>.mp4（NTFS 硬链接，失败就复制），并写一张 clips.csv（每镜起点帧、分段帧数、槽长），
给剪辑软件按帧摆片，也给 fcpxml.py 生成时间线。

来历：《光学设计方法史》`animation\对时\collect_final_4k.py`（12-09 晚）。作者：“不用拼成一个最终的。那个是上达芬奇再把每个拼合。
因为Bgm还没加”——所以不拼整章，每章只收分段 + 时刻表。原脚本写死了项目目录、章名、开场片名镜头；这里改成参数。

为什么是硬链接：同一个盘上不占空间，几 GB 的 4K 分段不用复制。但 manim 重渲一个类时会重写分段文件，硬链接留在旧内容上，
**某个类重渲以后要重跑本脚本**。12-10 起已经是同一个文件（os.path.samefile）的链接留着不动，只换不对的：
原来先删光再重建，文件被达芬奇之类的程序占着时删到一半报错，丢过 23 个链接。

输入
  --times  镜头表 csv：shot, start, dur（秒，start 从这一章配音第 0 秒算；dur = 下一镜开始 − 本镜开始，末镜到配音结尾 + 0.6 s）；
           有 seg 列时配 --seg 只取这一章
  sections manim 的 sections json（<媒体目录>\videos\<场景>\2160p60\sections\<类>.json）。给目录就在下面递归找
           `*/<--quality>/sections/*.json`，也可以直接给 json 文件
  --prefix 镜号前缀：分段的 section 名是 S01，镜头表里写 P0-S01 时用 --prefix P0-
  --tail   配音之后接着放的无旁白镜头，SHOT=秒（可多个，按顺序接在末镜后面；如开场片名 --tail P0-O5c=3.0）
输出
  --out    文件夹（NNN_<镜号>.mp4）；--clips 清单 csv（默认 <out>_clips.csv）；同名 _check.txt 是核对表
  clips.csv 列：order, shot, file, start_s, dur_s, start_frame, section_frames, slot_frames
    file 相对 clips.csv 所在的文件夹；start_frame = round(start_s × fps)；section_frames = 分段实际帧数（sections json 的 nb_frames）；
    slot_frames = 下一镜 start_frame − 本镜 start_frame（末镜 = round((start_s + dur_s) × fps) − start_frame）
  分段帧数和槽长一般相同，最多差 1 帧：长 1 帧在时间线上裁末帧，短 1 帧补 1 帧末帧（fcpxml.py 自动做，片段名带 “+1f”）。

用法（manim 的 venv；只读 json，不要 PyAV）：
  python -X utf8 collect_sections.py --times shot_times.csv --seg 2 --out E:\proj\final_4k\2_ch1 E:\proj\animation\ch1_method\media
  python -X utf8 collect_sections.py --times shot_times.csv --seg 1 --prefix P0- --tail P0-O5c=3.0 --out ...\1_opening ...\p0_opening\media
检查：缺镜、同一镜号出现在两个类里、不是 --expect（默认 3840x2160 / 60 / hevc）的分段都报错退出；差超过 1 帧的镜头在核对表里标出。
"""
import argparse
import csv
import glob
import json
import os
import shutil
import sys
from pathlib import Path


def find_jsons(paths, quality):
    out = []
    for p in paths:
        p = Path(p)
        if p.is_file() and p.suffix == ".json":
            out.append(p)
        elif p.is_dir():
            out += [Path(x) for x in glob.glob(str(p / "**" / quality / "sections" / "*.json"), recursive=True)]
        else:
            raise SystemExit(f"找不到 {p}")
    return sorted(set(out))


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # GBK console: file names like Göransson must not crash the print
    ap = argparse.ArgumentParser(description="manim 分段视频按镜头表收进一个文件夹（硬链接）+ clips.csv")
    ap.add_argument("sections", nargs="+", help="媒体目录或 sections json")
    ap.add_argument("--times", required=True, help="镜头表 csv（shot, start, dur[, seg]）")
    ap.add_argument("--seg", help="只取 seg 列等于它的行")
    ap.add_argument("--out", required=True, help="收进的文件夹")
    ap.add_argument("--clips", help="clips.csv 路径（默认 <out>_clips.csv）")
    ap.add_argument("--prefix", default="", help="section 名前面加的镜号前缀")
    ap.add_argument("--tail", action="append", default=[], help="SHOT=秒：配音后接着放的无旁白镜头")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--quality", default="2160p60", help="sections 所在的画质目录名")
    ap.add_argument("--expect", default="3840x2160/60/hevc", help="宽x高/帧率/编码，'-' 不查")
    ap.add_argument("--copy", action="store_true", help="复制而不是硬链接")
    a = ap.parse_args(argv)
    fps = a.fps

    rows = list(csv.DictReader(open(a.times, encoding="utf-8-sig")))
    if a.seg is not None:
        rows = [r for r in rows if str(r.get("seg", "")).strip() == str(a.seg)]
    if not rows:
        raise SystemExit("镜头表里没有行（--seg 对不上？）")
    rows.sort(key=lambda r: float(r["start"]))
    plan = [(r["shot"], float(r["start"]), float(r["dur"])) for r in rows]
    for t in a.tail:
        shot, sec = t.split("=")
        last = plan[-1]
        plan.append((shot, round(last[1] + last[2], 3), float(sec)))

    # 镜号 → 分段视频
    vids = {}
    for js in find_jsons(a.sections, a.quality):
        for s in json.load(open(js, encoding="utf8")):
            name = a.prefix + s["name"]
            p = os.path.join(os.path.dirname(js), s["video"])
            if not os.path.exists(p):
                continue
            assert name not in vids, f"{name} in two classes: {vids[name][0]} / {p}"
            vids[name] = (p, s)
    missing = [p[0] for p in plan if p[0] not in vids]
    assert not missing, f"no {a.quality} section for: {missing}"
    if a.expect != "-":
        size, rate, codec = a.expect.split("/")
        w, h = (int(x) for x in size.lower().split("x"))
        bad = []
        for shot, _, _ in plan:
            s = vids[shot][1]
            if (int(s["width"]), int(s["height"])) != (w, h) or s["avg_frame_rate"] != f"{rate}/1" or s["codec_name"] != codec:
                bad.append((shot, s["width"], s["height"], s["avg_frame_rate"], s["codec_name"]))
        assert not bad, f"not {a.expect}: {bad}"

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    clips_path = Path(a.clips) if a.clips else out_dir.parent / f"{out_dir.name}_clips.csv"
    rel_dir = os.path.relpath(out_dir, clips_path.parent)
    # 已经是同一个文件（硬链接指向现在的分段）的留着不动；不是的才删了重建；删不掉的列出来
    want = {f"{i + 1:03d}_{shot}.mp4": vids[shot][0] for i, (shot, _, _) in enumerate(plan)}
    locked = []
    for f in glob.glob(str(out_dir / "[0-9][0-9][0-9]_*.mp4")):
        name = os.path.basename(f)
        if name in want and os.path.samefile(f, want[name]):
            continue
        try:
            os.remove(f)
        except PermissionError:
            locked.append(name)
    starts = [int(round(st * fps)) for _, st, _ in plan]
    lines, report, n_link, n_copy = [], [], 0, 0
    for i, (shot, st, dur) in enumerate(plan):
        f0 = starts[i]
        f1 = starts[i + 1] if i + 1 < len(plan) else int(round((st + dur) * fps))
        src, s = vids[shot]
        fn = f"{i + 1:03d}_{shot}.mp4"
        dst = out_dir / fn
        if dst.exists() and os.path.samefile(dst, src):
            n_link += 1
        else:
            try:
                if a.copy:
                    raise OSError("copy requested")
                os.link(src, dst)
                n_link += 1
            except FileExistsError:
                locked.append(fn + " (stale, in use)")
            except OSError:
                shutil.copy2(src, dst)
                n_copy += 1
        nf = int(s["nb_frames"])
        slot = f1 - f0
        lines.append([i + 1, shot, os.path.join(rel_dir, fn).replace("\\", "/"), f"{st:.3f}", f"{dur:.3f}", f0, nf, slot])
        report.append((shot, nf, round(dur * fps), nf - round(dur * fps), slot, nf - slot))
    if locked:
        print("IN USE (could not replace; close the program holding them and rerun): " + ", ".join(locked))
    with open(clips_path, "w", encoding="utf-8-sig", newline="") as fo:
        w = csv.writer(fo)
        w.writerow(["order", "shot", "file", "start_s", "dur_s", "start_frame", "section_frames", "slot_frames"])
        w.writerows(lines)
    total = starts[-1] + lines[-1][7]
    chk = [f"{len(plan)} clips -> {out_dir}  (hard links {n_link}, copies {n_copy})",
           f"timeline end frame {total} = {total / fps:.3f} s @ {fps} fps",
           "shot        section  dur*fps  sec-dur  slot  sec-slot"]
    for shot, nf, dfr, dd, slot, ds in report:
        flag = "  <-- off by > 1 frame" if abs(dd) > 1 or abs(ds) > 1 else ""
        chk.append(f"{shot:<10} {nf:7d} {dfr:7d} {dd:+7d} {slot:6d} {ds:+8d}{flag}")
    worst_d = max(abs(r[3]) for r in report)
    worst_s = max(abs(r[5]) for r in report)
    chk.append(f"max |section - dur*fps| = {worst_d} frames; max |section - slot| = {worst_s} frames")
    clips_path.with_name(clips_path.stem + "_check.txt").write_text("\n".join(chk) + "\n", encoding="utf8")
    print("\n".join(chk[:2] + chk[-1:]))
    print(f"-> {clips_path}")
    return 1 if locked else 0


if __name__ == "__main__":
    sys.exit(main())
