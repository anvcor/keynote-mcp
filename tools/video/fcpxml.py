# -*- coding: utf-8 -*-
r"""FCPXML 1.9 时间线：生成（DaVinci Resolve / FilmCraft / Final Cut 都能导入）+ 独立解析自检。库 + 命令行。

来历：《光学设计方法史》`animation\对时\make_fcpxml.py`（2026-12-10，初版全片时间线 01:35:13:57、845 段画面）。
那个脚本写死了章节、配音、片尾配乐和预告片 EDL 的格式；这里只收通用的部分：文档模型（Doc / Timeline）、时间换算、
媒体探测（PyAV）、独立解析（load_placements），加一个按 clips.csv 摆片的命令行。预告片那种逐行 EDL（定格、裁切铺满、
从黑淡入）在原脚本里，要用时照它的 read_trailer_edl / generate_trailer 改。

摆法（和 collect_sections.py 的 clips.csv 一致）：
  * 视频 = 主故事线（spine，V1）。每个分段按 clips.csv 的 start_frame 放（时间写成 N/60s，帧精确），一段接一段首尾相接；
    分段比槽长 1 帧时裁掉末帧；分段比槽短 1 帧时在它后面补一个 1 帧的「末帧延长」片段（同一文件的最后一帧，名字带「+1f」），
    不留黑帧空隙，下一镜仍照 csv 起点。那一期全片有 277 处这样的补帧。移动或删除某个镜头时，连同它后面的 +1f 一起动。
  * 配音 = 连接片段 lane -1（A1），每段一条，起点 = 本段第 0 帧；配乐 = lane -2（A2），可给源入点。
  * 每段第一个片段上一个 marker（FCPXML 没有序列级标记，只能挂在片段上；FilmCraft 导入后是序列标记，达芬奇里可能是片段标记）。
  * 媒体一律引用原文件（绝对路径 file:///E:/...，中文按 URL 编码），不复制、不转码。搬到 Mac 时整体替换前缀（见下）。

命令行（要 PyAV 读媒体时长）：
  python -X utf8 fcpxml.py clips <out.fcpxml> --seg "<clips.csv>;<配音.mp3>;<标记名>" [--seg ...] [--fps 60] [--size 3840x2160]
                                  [--event 名] [--project 名]
      多个 --seg 按顺序首尾相接（全片）；只给一个就是单章。分号分开的三项里后两项可以空。
      音频写成 路径[@源入点秒][#轨]，如 "credits_clips.csv;E:\music\Apollo.flac@122#-2;片尾"（轨默认 -1 = A1；-2 = A2）。
      写完自动 check。
  python -X utf8 fcpxml.py check <out.fcpxml> --seg ...  [--probe]   独立解析 XML，逐个片段对 csv（轨、起点帧、长度、源入点）；
                                                                     --probe 再用 PyAV 数每个分段文件的帧数对 section_frames
  python -X utf8 fcpxml.py info <file.fcpxml>                         列出每条轨的片段数、标记、总长
clips.csv 的列：file（相对 csv 所在文件夹，或绝对路径）、start_frame（旧名 start_frame60 也认）、section_frames、slot_frames；
section_frames 空着就用 PyAV 数，slot_frames 空着就取下一镜起点 − 本镜起点（末镜 = section_frames）。

导入：
  DaVinci Resolve：新建空项目 → File ▸ Import ▸ Timeline…（Ctrl+Shift+I）→ 勾「Automatically import source clips into media pool」，
  第一次勾「Automatically set project settings」（Resolve 的时间线帧率在项目里加过媒体以后就不能改，所以要新项目）。音量关键帧不一定带得进去。
  FilmCraft：File ▸ Import…；无界面：filmcraft-cli --save-as x.fcproj run script.jsonl（file.newProject + file.import），见 verify_fcpxml.py。
搬到 Mac：sed -i '' 's#file:///E:/Download/项目/#file:///Users/<你>/项目/#g' *.fcpxml（中文目录名在 XML 里是 URL 编码，前缀要照编码后的写），
  或导入后在 Resolve 媒体池 Relink Selected Clips… 指向新文件夹。
"""
import argparse
import csv
import math
import sys
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

FPS = 60
LANE_VOICE = -1
LANE_MUSIC = -2


# ----------------------------------------------------------------------------- media probing
_probe_cache = {}


def probe(path):
    """{'video': {...} | None, 'audio': {...} | None, 'duration': Fraction} via PyAV."""
    path = Path(path)
    if path in _probe_cache:
        return _probe_cache[path]
    import av
    info = {"video": None, "audio": None, "duration": None}
    with av.open(str(path)) as c:
        if c.duration:
            info["duration"] = Fraction(c.duration, 1_000_000)
        for s in c.streams:
            if s.type == "video" and info["video"] is None:
                if path.suffix.lower() in (".flac", ".mp3", ".wav", ".m4a", ".aac", ".aif", ".aiff"):
                    continue                      # cover art, not video
                rate = Fraction(s.average_rate or s.guessed_rate)
                dur = Fraction(s.duration * s.time_base) if s.duration else info["duration"]
                info["video"] = {"width": s.codec_context.width, "height": s.codec_context.height,
                                 "rate": rate, "frames": s.frames, "duration": dur}
            elif s.type == "audio" and info["audio"] is None:
                cc = s.codec_context
                dur = Fraction(s.duration * s.time_base) if s.duration else info["duration"]
                info["audio"] = {"rate": cc.sample_rate, "channels": cc.channels, "duration": dur}
    _probe_cache[path] = info
    return info


# ----------------------------------------------------------------------------- time helpers
def t_frames(n, fps=FPS):
    """frame count -> FCPXML time 'N/fps s' (0 -> '0s')."""
    n = int(n)
    return "0s" if n == 0 else t_frac(Fraction(n, fps))


def t_frac(x):
    """Fraction seconds -> FCPXML rational time."""
    x = Fraction(x)
    if x == 0:
        return "0s"
    if x.denominator == 1:
        return f"{x.numerator}s"
    return f"{x.numerator}/{x.denominator}s"


def parse_t(s):
    """FCPXML time string -> Fraction seconds."""
    if s is None:
        return Fraction(0)
    s = s.strip()
    assert s.endswith("s"), s
    s = s[:-1]
    if "/" in s:
        a, b = s.split("/")
        return Fraction(int(a), int(b))
    return Fraction(s)


def file_url(path):
    p = Path(path).resolve().as_posix()          # E:/Download/...
    return "file:///" + quote(p, safe="/:")


def url_to_path(url):
    u = urlparse(url)
    p = unquote(u.path)
    if len(p) > 2 and p[0] == "/" and p[2] == ":":
        p = p[1:]
    return Path(p)


def tc(frames, fps=FPS):
    s, f = divmod(int(frames), fps)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"


# ----------------------------------------------------------------------------- document model
class Doc:
    """One FCPXML document = resources + one project/sequence."""

    def __init__(self, fps=FPS, width=3840, height=2160, event="timeline"):
        self.fps = fps
        self.event = event
        self.formats = {}      # key -> id
        self.format_attrs = []
        self.assets = {}       # path (or (path, "video-only")) -> id
        self.asset_attrs = []
        self.effects = {}      # name -> id
        self.effect_attrs = []
        self.next_id = 1
        self.size = (width, height)
        name = f"FFVideoFormat{width}x{height}p{fps}" if Fraction(fps).denominator == 1 else None
        self.fmt_seq = self.format_for(width, height, Fraction(fps), name)

    def _rid(self):
        r = f"r{self.next_id}"
        self.next_id += 1
        return r

    def format_for(self, w, h, rate, name=None):
        key = (w, h, Fraction(rate))
        if key in self.formats:
            return self.formats[key]
        rid = self._rid()
        fd = 1 / Fraction(rate)
        attrs = {"id": rid}
        if name:
            attrs["name"] = name
        attrs.update({"frameDuration": t_frac(fd), "width": str(w), "height": str(h),
                      "colorSpace": "1-1-1 (Rec. 709)"})
        self.formats[key] = rid
        self.format_attrs.append(attrs)
        return rid

    def effect(self, name, uid):
        if name not in self.effects:
            rid = self._rid()
            self.effects[name] = rid
            self.effect_attrs.append({"id": rid, "name": name, "uid": uid})
        return self.effects[name]

    def asset_video(self, path, frames=None, rate=None, w=None, h=None, audio=None, fmt=None):
        """Video asset. frames: frame count (duration = frames / rate). audio=None -> declared video-only."""
        path = Path(path)
        rate = Fraction(self.fps if rate is None else rate)
        w, h = (w or self.size[0]), (h or self.size[1])
        key = path if audio else (path, "video-only")
        if key in self.assets:
            return self.assets[key]
        if frames is None:
            v = probe(path)["video"]
            frames = v["frames"] or round(v["duration"] * rate)
        rid = self._rid()
        fmt = fmt or (self.fmt_seq if (w, h, rate) == (self.size[0], self.size[1], Fraction(self.fps))
                      else self.format_for(w, h, rate))
        dur = Fraction(frames) / rate
        attrs = {"id": rid, "name": path.stem, "start": "0s", "duration": t_frac(dur),
                 "hasVideo": "1", "format": fmt, "videoSources": "1"}
        if audio:
            attrs.update({"hasAudio": "1", "audioSources": "1", "audioChannels": str(audio["channels"]),
                          "audioRate": str(audio["rate"])})
        else:
            attrs["hasAudio"] = "0"
        self.assets[key] = rid
        self.asset_attrs.append((attrs, file_url(path)))
        return rid

    def asset_audio(self, path, name=None):
        path = Path(path)
        if path in self.assets:
            return self.assets[path]
        info = probe(path)["audio"]
        rid = self._rid()
        sr = info["rate"]
        dur = Fraction(round(info["duration"] * sr), sr)           # whole samples
        attrs = {"id": rid, "name": name or path.stem, "start": "0s", "duration": t_frac(dur),
                 "hasVideo": "0", "hasAudio": "1", "audioSources": "1",
                 "audioChannels": str(info["channels"]), "audioRate": str(sr)}
        self.assets[path] = rid
        self.asset_attrs.append((attrs, file_url(path)))
        return rid

    def write(self, path, project_name, timeline):
        root = ET.Element("fcpxml", {"version": "1.9"})
        res = ET.SubElement(root, "resources")
        for a in self.format_attrs:
            ET.SubElement(res, "format", a)
        for a in self.effect_attrs:
            ET.SubElement(res, "effect", a)
        for a, url in self.asset_attrs:
            el = ET.SubElement(res, "asset", a)
            ET.SubElement(el, "media-rep", {"kind": "original-media", "src": url})
        lib = ET.SubElement(root, "library")
        ev = ET.SubElement(lib, "event", {"name": self.event})
        pr = ET.SubElement(ev, "project", {"name": project_name})
        timeline.build(pr, self.fmt_seq)
        ET.indent(root, space="  ")
        body = ET.tostring(root, encoding="unicode")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n\n')
            f.write(body)
            f.write("\n")


class Timeline:
    """Spine of contiguous items + connected clips + markers, all placed by absolute frame."""

    def __init__(self, fps=FPS):
        self.fps = fps
        self.spine = []        # dicts: kind clip|gap, abs, frames, ref, name, start(Fraction), fmt, extra
        self.connected = []    # dicts: abs, lane, ref, name, start, frames, role, extra
        self.markers = []      # (abs, value)
        self.transitions = []  # (abs, frames, name, [filter elements])

    @property
    def end(self):
        return self.spine[-1]["abs"] + self.spine[-1]["frames"] if self.spine else 0

    def add_spine_clip(self, abs_f, frames, ref, name, start=Fraction(0), fmt=None, extra=None):
        if abs_f > self.end:
            self.add_gap(self.end, abs_f - self.end)
        if abs_f != self.end:
            raise ValueError(f"spine overlap at frame {abs_f} (spine ends {self.end}): {name}")
        self.spine.append({"kind": "clip", "abs": abs_f, "frames": int(frames), "ref": ref, "name": name,
                           "start": Fraction(start), "fmt": fmt, "extra": extra or {}})

    def add_gap(self, abs_f, frames):
        if frames <= 0:
            return
        self.spine.append({"kind": "gap", "abs": abs_f, "frames": int(frames), "name": "Gap",
                           "start": Fraction(0)})

    def add_connected(self, abs_f, lane, ref, name, frames, start=Fraction(0), role=None, extra=None):
        self.connected.append({"abs": abs_f, "lane": lane, "ref": ref, "name": name, "frames": int(frames),
                               "start": Fraction(start), "role": role, "extra": extra or {}})

    def add_marker(self, abs_f, value):
        self.markers.append((abs_f, value))

    def add_transition(self, abs_f, frames, name, filters):
        """Transition element placed in the spine just before the spine item that starts at abs_f
        (at frame 0 = fade in from black)."""
        self.transitions.append((abs_f, int(frames), name, filters))

    def _parent_index(self, abs_f):
        for i, it in enumerate(self.spine):
            if it["abs"] <= abs_f < it["abs"] + it["frames"]:
                return i
        raise ValueError(f"no spine item at frame {abs_f}")

    def build(self, project_el, fmt):
        fps = self.fps
        # cover every connected clip / marker with the spine
        need = max([c["abs"] + c["frames"] for c in self.connected] + [m[0] + 1 for m in self.markers] + [0])
        if need > self.end:
            self.add_gap(self.end, need - self.end)
        seq = ET.SubElement(project_el, "sequence", {
            "format": fmt, "duration": t_frames(self.end, fps), "tcStart": "0s", "tcFormat": "NDF",
            "audioLayout": "stereo", "audioRate": "48k"})
        spine = ET.SubElement(seq, "spine")
        children = {i: {"conn": [], "mark": []} for i in range(len(self.spine))}
        for c in sorted(self.connected, key=lambda c: (c["abs"], -c["lane"])):
            children[self._parent_index(c["abs"])]["conn"].append(c)
        for m in sorted(self.markers):
            children[self._parent_index(m[0])]["mark"].append(m)
        trans = {}
        for t in self.transitions:
            idx = next(i for i, it in enumerate(self.spine) if it["abs"] == t[0])
            trans.setdefault(idx, []).append(t)
        for i, it in enumerate(self.spine):
            for abs_f, frames, name, filters in trans.get(i, []):
                te = ET.SubElement(spine, "transition", {"name": name, "offset": t_frames(abs_f, fps),
                                                         "duration": t_frames(frames, fps)})
                for f in filters:
                    te.append(f)
            if it["kind"] == "gap":
                el = ET.SubElement(spine, "gap", {"name": "Gap", "offset": t_frames(it["abs"], fps),
                                                  "start": "0s", "duration": t_frames(it["frames"], fps)})
            else:
                a = {"ref": it["ref"], "name": it["name"], "offset": t_frames(it["abs"], fps),
                     "start": t_frac(it["start"]), "duration": t_frames(it["frames"], fps)}
                if it.get("fmt"):
                    a["format"] = it["fmt"]
                a["tcFormat"] = "NDF"
                a.update(it["extra"].get("attrs", {}))
                el = ET.SubElement(spine, "asset-clip", a)
                for sub in it["extra"].get("children", []):
                    el.append(sub)
            for c in children[i]["conn"]:
                local = it["start"] + Fraction(c["abs"] - it["abs"], fps)
                a = {"ref": c["ref"], "lane": str(c["lane"]), "name": c["name"], "offset": t_frac(local),
                     "start": t_frac(c["start"]), "duration": t_frames(c["frames"], fps)}
                if c["role"]:
                    a["audioRole"] = c["role"]
                a.update(c["extra"].get("attrs", {}))
                ce = ET.SubElement(el, "asset-clip", a)
                for sub in c["extra"].get("children", []):
                    ce.append(sub)
            for m_abs, value in children[i]["mark"]:
                local = it["start"] + Fraction(m_abs - it["abs"], fps)
                ET.SubElement(el, "marker", {"start": t_frac(local), "duration": t_frames(1, fps), "value": value})
        return seq


# ----------------------------------------------------------------------------- independent reader
def _clip_adjustments(el):
    """timeMap points, adjust-conform / adjust-transform / adjust-volume of one clip element."""
    d = {}
    tm = el.find("timeMap")
    if tm is not None:
        d["timemap"] = [(parse_t(t.get("time")), parse_t(t.get("value"))) for t in tm.findall("timept")]
    c = el.find("adjust-conform")
    if c is not None:
        d["conform"] = c.get("type")
    t = el.find("adjust-transform")
    if t is not None:
        d["scale"] = [float(x) for x in (t.get("scale") or "1 1").split()]
        d["position"] = [float(x) for x in (t.get("position") or "0 0").split()]
    v = el.find("adjust-volume")
    if v is not None:
        d["volume"] = v.get("amount")
    n = el.find("note")
    if n is not None:
        d["note"] = n.text
    return d


def sequence_info(xml_path):
    """{'fps': int|Fraction, 'width', 'height', 'frames'} of the (single) sequence."""
    root = ET.parse(xml_path).getroot()
    formats = {f.get("id"): f for f in root.iter("format")}
    seq = root.find("./library/event/project/sequence")
    fmt = formats[seq.get("format")]
    fps = 1 / parse_t(fmt.get("frameDuration"))
    fps = int(fps) if fps.denominator == 1 else fps
    return {"fps": fps, "width": int(fmt.get("width")), "height": int(fmt.get("height")),
            "frames": parse_t(seq.get("duration")) * fps}


def load_placements(xml_path):
    """Independent reader: every asset-clip/gap with absolute frame, lane, start, duration, src, markers.
    Returns (placements, markers, sequence_frames)."""
    root = ET.parse(xml_path).getroot()
    assert root.tag == "fcpxml" and root.get("version", "").startswith("1."), "not FCPXML 1.x"
    fps = sequence_info(xml_path)["fps"]
    assets = {a.get("id"): a for a in root.iter("asset")}
    seq = root.find("./library/event/project/sequence")
    spine = seq.find("spine")
    out, markers = [], []
    run = Fraction(0)
    for el in spine:
        off, dur = parse_t(el.get("offset")), parse_t(el.get("duration"))
        if el.tag == "transition":            # overlaps the edit point, does not advance the spine
            out.append({"tag": "transition", "name": el.get("name"), "lane": 0, "abs": off * fps,
                        "frames": dur * fps, "start": Fraction(0), "src": None, "asset": None})
            continue
        if off != run:
            raise AssertionError(f"spine not contiguous at {el.get('name')}: offset {off} != {run}")
        run += dur
        pstart = parse_t(el.get("start"))
        rec = {"tag": el.tag, "name": el.get("name"), "lane": 0, "abs": off * fps, "frames": dur * fps,
               "start": pstart, "src": None, "asset": None}
        if el.tag == "asset-clip":
            a = assets[el.get("ref")]
            rec["src"] = url_to_path(a.find("media-rep").get("src"))
            rec["asset"] = a
            rec.update(_clip_adjustments(el))
        out.append(rec)
        for ch in el:
            if ch.tag == "asset-clip":
                a = assets[ch.get("ref")]
                local = parse_t(ch.get("offset"))
                out.append({"tag": "asset-clip", "name": ch.get("name"), "lane": int(ch.get("lane")),
                            "abs": (off + local - pstart) * fps, "frames": parse_t(ch.get("duration")) * fps,
                            "start": parse_t(ch.get("start")), "src": url_to_path(a.find("media-rep").get("src")),
                            "asset": a, **_clip_adjustments(ch)})
            elif ch.tag == "marker":
                markers.append(((off + parse_t(ch.get("start")) - pstart) * fps, ch.get("value")))
    seq_frames = parse_t(seq.get("duration")) * fps
    assert seq_frames == run * fps, f"sequence duration {seq_frames} != spine {run * fps}"
    for p in out:
        for k in ("abs", "frames"):
            assert Fraction(p[k]).denominator == 1, f"{p['name']} {k} not on the {fps} fps grid: {p[k]}"
            p[k] = int(p[k])
        # media range
        if p["asset"] is not None:
            a_dur = parse_t(p["asset"].get("duration"))
            last = max(v for _, v in p["timemap"]) if p.get("timemap") else p["start"] + Fraction(p["frames"], fps)
            if last > a_dur + Fraction(1, 1_000_000):
                raise AssertionError(f"{p['name']} runs past the end of its media")
    markers = [(int(m), v) for m, v in markers]
    return out, markers, int(seq_frames)


# ----------------------------------------------------------------------------- clips.csv -> timeline
def read_clips(csv_path):
    csv_path = Path(csv_path)
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise SystemExit(f"{csv_path}: empty")
    for r in rows:
        p = Path(r["file"])
        r["path"] = p if p.is_absolute() else (csv_path.parent / p)
        r["start_frame"] = int(r.get("start_frame") or r["start_frame60"])
        sf = (r.get("section_frames") or "").strip()
        r["section_frames"] = int(sf) if sf else None
        sl = (r.get("slot_frames") or "").strip()
        r["slot_frames"] = int(sl) if sl else None
    rows.sort(key=lambda r: r["start_frame"])
    for i, r in enumerate(rows):
        if r["section_frames"] is None:
            v = probe(r["path"])["video"]
            r["section_frames"] = v["frames"] or round(v["duration"] * v["rate"])
        if r["slot_frames"] is None:
            r["slot_frames"] = (rows[i + 1]["start_frame"] - r["start_frame"]) if i + 1 < len(rows) else r["section_frames"]
    return rows


def parse_seg(spec):
    """'clips.csv;audio[@in][#lane];marker' -> dict."""
    parts = (spec.split(";") + ["", ""])[:3]
    csvp, aud, marker = (x.strip() for x in parts)
    audio = None
    if aud:
        lane = LANE_VOICE
        if "#" in aud:
            aud, ln = aud.rsplit("#", 1)
            lane = int(ln)
        a_in = Fraction(0)
        if "@" in aud:
            aud, ai = aud.rsplit("@", 1)
            a_in = Fraction(ai)
        audio = {"path": Path(aud), "in": a_in, "lane": lane}
    return {"csv": Path(csvp), "audio": audio, "marker": marker or None}


def audio_frames(audio, length, fps):
    dur = probe(audio["path"])["audio"]["duration"]
    return min(math.floor((dur - audio["in"]) * fps), length)


def plan_segment(seg, base, fps):
    """Expected placements of one segment (independent of Timeline): [(lane, abs, frames, start, path)], length, rows."""
    rows = read_clips(seg["csv"])
    exp = []
    for r in rows:
        sec, slot = r["section_frames"], r["slot_frames"]
        exp.append((0, base + r["start_frame"], min(sec, slot), Fraction(0), r["path"]))
        if sec < slot:
            if slot - sec > 1:
                raise ValueError(f"{r['path'].name}: section {sec} shorter than slot {slot} by more than 1 frame")
            exp.append((0, base + r["start_frame"] + sec, 1, Fraction(sec - 1, fps), r["path"]))
    length = rows[-1]["start_frame"] + rows[-1]["slot_frames"]
    if seg["audio"]:
        a = seg["audio"]
        exp.append((a["lane"], base, audio_frames(a, length, fps), a["in"], a["path"]))
    return exp, length, rows


def add_segment(doc, tl, base, seg):
    """Place one segment at absolute frame `base`; returns segment length in frames."""
    fps = doc.fps
    rows = read_clips(seg["csv"])
    for r in rows:
        ref = doc.asset_video(r["path"], frames=r["section_frames"])
        sec, slot = r["section_frames"], r["slot_frames"]
        stem = Path(r["file"]).stem
        tl.add_spine_clip(base + r["start_frame"], min(sec, slot), ref, stem, fmt=doc.fmt_seq)
        if sec < slot:
            if slot - sec > 1:
                raise ValueError(f"{stem}: section {sec} shorter than slot {slot} by more than 1 frame")
            tl.add_spine_clip(base + r["start_frame"] + sec, slot - sec, ref, f"{stem} +1f",
                              start=Fraction(sec - 1, fps), fmt=doc.fmt_seq)
    length = rows[-1]["start_frame"] + rows[-1]["slot_frames"]
    if seg["audio"]:
        a = seg["audio"]
        aref = doc.asset_audio(a["path"])
        role = "music" if a["lane"] == LANE_MUSIC else "dialogue"
        tl.add_connected(base, a["lane"], aref, a["path"].stem, audio_frames(a, length, fps), start=a["in"], role=role)
    if seg["marker"]:
        tl.add_marker(base, seg["marker"])
    return length


def check(xml_path, segs, fps, probe_frames=False):
    placements, markers, seq_frames = load_placements(xml_path)
    got = sorted((p["lane"], p["abs"], p["frames"], p["start"], Path(p["src"]).resolve())
                 for p in placements if p["tag"] == "asset-clip")
    exp, exp_markers, base = [], [], 0
    for seg in segs:
        e, length, rows = plan_segment(seg, base, fps)
        exp += e
        if seg["marker"]:
            exp_markers.append((base, seg["marker"]))
        if probe_frames:
            for r in rows:
                v = probe(r["path"])["video"]
                if v["frames"] and v["frames"] != r["section_frames"]:
                    raise AssertionError(f"{r['path'].name}: file has {v['frames']} frames, csv section_frames {r['section_frames']}")
        base += length
    exp = sorted((l, a, f, s, Path(p).resolve()) for l, a, f, s, p in exp)
    if got != exp:
        gs, es = set(got), set(exp)
        raise AssertionError(f"{Path(xml_path).name}: placements differ; missing {sorted(es - gs)[:5]} extra {sorted(gs - es)[:5]}")
    if sorted(markers) != sorted(exp_markers):
        raise AssertionError(f"{Path(xml_path).name}: markers {markers} != {exp_markers}")
    if seq_frames != base:
        raise AssertionError(f"{Path(xml_path).name}: sequence {seq_frames} f != expected {base} f")
    for p in placements:
        if p["src"] is not None and not Path(p["src"]).exists():
            raise AssertionError(f"missing media {p['src']}")
    n_v = sum(1 for p in placements if p["tag"] == "asset-clip" and p["lane"] == 0)
    n_hold = sum(1 for p in placements if p["tag"] == "asset-clip" and p["lane"] == 0 and p["name"].endswith("+1f"))
    return {"frames": seq_frames, "video_clips": n_v, "hold": n_hold, "markers": len(markers),
            "audio": sum(1 for p in placements if p["lane"] < 0)}


def info(xml_path):
    si = sequence_info(xml_path)
    placements, markers, seq_frames = load_placements(xml_path)
    lanes = {}
    for p in placements:
        if p["tag"] == "asset-clip":
            lanes[p["lane"]] = lanes.get(p["lane"], 0) + 1
    fps = si["fps"]
    print(f"{Path(xml_path).name}: {si['width']}x{si['height']} @ {fps} fps, {seq_frames} f = {seq_frames / fps:.3f} s"
          + (f" = {tc(seq_frames, fps)}" if isinstance(fps, int) else ""))
    print("  clips per lane:", {(f'V{l + 1}' if l >= 0 else f'A{-l}'): n for l, n in sorted(lanes.items(), reverse=True)},
          " +1f holds:", sum(1 for p in placements if p["name"] and p["name"].endswith("+1f")))
    for m, v in markers:
        print(f"  marker {tc(m, fps) if isinstance(fps, int) else m}  {v}")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # GBK console: file names like Göransson must not crash the print
    ap = argparse.ArgumentParser(description="FCPXML 1.9 from clips.csv (+ audio), with an independent re-check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("clips", "check"):
        p = sub.add_parser(name)
        p.add_argument("xml")
        p.add_argument("--seg", action="append", required=True, help='"clips.csv;audio[@in][#lane];marker"')
        p.add_argument("--fps", type=int, default=FPS)
        if name == "clips":
            p.add_argument("--size", default="3840x2160")
            p.add_argument("--event", default="timeline")
            p.add_argument("--project", help="project / sequence name (default: file stem)")
        else:
            p.add_argument("--probe", action="store_true", help="count frames of every clip file with PyAV")
    p = sub.add_parser("info")
    p.add_argument("xml")
    a = ap.parse_args(argv)
    if a.cmd == "info":
        info(a.xml)
        return 0
    segs = [parse_seg(s) for s in a.seg]
    if a.cmd == "clips":
        w, h = (int(x) for x in a.size.lower().split("x"))
        doc, tl = Doc(fps=a.fps, width=w, height=h, event=a.event), Timeline(fps=a.fps)
        base = 0
        for seg in segs:
            n = add_segment(doc, tl, base, seg)
            print(f"  {seg['csv'].name:24s} start {base:7d} f = {tc(base, a.fps)}   length {n:6d} f = {n / a.fps:8.3f} s")
            base += n
        out = Path(a.xml)
        doc.write(out, a.project or out.stem, tl)
        print(f"written {out}: {base} f = {base / a.fps:.3f} s = {tc(base, a.fps)}")
    r = check(a.xml, segs, a.fps, probe_frames=getattr(a, "probe", False))
    print(f"check OK: video {r['video_clips']} clips (+1f holds {r['hold']}), audio {r['audio']}, markers {r['markers']}, "
          f"{r['frames']} f")
    return 0


if __name__ == "__main__":
    sys.exit(main())
