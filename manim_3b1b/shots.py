"""镜号工具：让场景里的每一段和分镜表的镜号一一对应，能按配音时长对时，能按镜号出检查图。

场景里这样用：

    from shots import Shots

    class MyScene(Scene):
        def construct(self):
            S = Shots(self)          # 可选读 timing.json（每个镜号的配音秒数）、环境变量 SHOTS（只渲染这几个镜头）
            S.start("S01")           # 开一段，名字就是分镜表的镜号
            self.play(...)
            S.start("S02")           # 上一段到此结束：timing.json 里有 S01 的时长就先 wait 补足，再开 S02
            self.play(...)
            S.finish()               # 补足最后一段，打印每段的动画时长和配音时长

渲染加 --save_sections，每个镜头另出一个 mp4，在 media/videos/<文件名>/<质量>/sections/。
只改了几个镜头时：$env:SHOTS="S03,S05"; fastrender.py render -ql ...  其余镜头只算不画，几秒就到（出片命令见 工作流.md「出片命令」）。

命令行（用 manim 的 venv 里的 python）：

    python shots.py sheet  <sections 目录> <out.jpg> [Scene名]   每个镜头取首、中、末三帧，左边标镜号和时长；镜头多时分页
    python shots.py estimate <讲解稿.md> <timing.json> [--cps 4.5] 还没配音时按字数估时长（以镜号开头的行算旁白）
    python shots.py timing <配音目录> <timing.json> [--pad 0.4]    读 S01.mp3、S02.wav… 的时长，加上停顿写成 timing.json
    python shots.py voice  <sections 目录> <配音目录> <out.wav> [--lead 0]
                                                               每段配音放到它那个镜头开始的时刻，拼成一条和整段 mp4 等长的 wav

timing.json 的格式：{"S01": 6.3, "S02": 4.1, ...}，单位秒，是这个镜头最少要放多长。
"""
import json
import os
import sys


class Shots:
    def __init__(self, scene, timing=None, only=None):
        self.scene = scene
        self.timing = {}
        path = os.environ.get("SHOTS_TIMING") or timing or "timing.json"
        if path and os.path.exists(path):
            with open(path, encoding="utf8") as f:
                self.timing = json.load(f)
        env = only if only is not None else os.environ.get("SHOTS", "")
        self.only = {s.strip() for s in env.split(",") if s.strip()} if isinstance(env, str) else set(env)
        self.cur, self.t0, self.log = None, 0.0, []

    def _now(self):
        return self.scene.renderer.time

    def _close(self):
        if self.cur is None:
            return
        used = self._now() - self.t0
        want = float(self.timing.get(self.cur, 0.0))
        if want > used + 1e-3:
            self.scene.wait(want - used)
        self.log.append((self.cur, used, want))

    def start(self, shot_id):
        self._close()
        skip = bool(self.only) and shot_id not in self.only
        self.scene.next_section(shot_id, skip_animations=skip)
        self.cur, self.t0 = shot_id, self._now()

    def finish(self):
        self._close()
        self.cur = None
        print("shot   anim(s)  voice(s)  note")
        for sid, used, want in self.log:
            note = ""
            if want and used > want + 0.05:
                note = f"animation is {used - want:.1f} s longer than the voice"
            print(f"{sid:<6} {used:7.2f}  {want:8.2f}  {note}")


# ---------------------------------------------------------------- 命令行

def _frames(path, fracs):
    import av
    c = av.open(path)
    st = c.streams.video[0]
    frames = [f.to_image() for f in c.decode(st)]
    c.close()
    if not frames:
        return [], 0.0
    fps = float(st.average_rate) if st.average_rate else 30.0
    picks = [frames[min(len(frames) - 1, int(round(fr * (len(frames) - 1))))] for fr in fracs]
    return picks, len(frames) / fps


def cmd_sheet(sec_dir, out, scene=None):
    from PIL import Image, ImageDraw
    secs = _sections(sec_dir, scene)
    if os.path.isfile(sec_dir):
        sec_dir = os.path.dirname(sec_dir)
    tw, lab, per_page = 480, 110, 8
    rows = []
    for s in secs:
        p = os.path.join(sec_dir, s["video"])
        if not os.path.exists(p):
            continue
        ims, dur = _frames(p, (0.0, 0.5, 1.0))
        if ims:
            rows.append((s["name"], dur, [im.resize((tw, round(im.height * tw / im.width))) for im in ims]))
    if not rows:
        sys.exit("no section videos found")
    th = rows[0][2][0].height
    base, ext = os.path.splitext(out)
    pages = [rows[i:i + per_page] for i in range(0, len(rows), per_page)]
    for k, page in enumerate(pages):
        sheet = Image.new("RGB", (lab + 3 * tw + 8, len(page) * (th + 6)), (36, 36, 36))
        d = ImageDraw.Draw(sheet)
        for r, (name, dur, ims) in enumerate(page):
            y = r * (th + 6)
            d.text((8, y + 8), name, fill=(255, 221, 0))
            d.text((8, y + 26), f"{dur:.1f} s", fill=(200, 200, 200))
            d.text((8, y + 44), "first / mid / last", fill=(120, 120, 120))
            for j, im in enumerate(ims):
                sheet.paste(im, (lab + j * (tw + 4), y))
        name = out if len(pages) == 1 else f"{base}_{k + 1}{ext}"
        sheet.save(name, quality=85)
        print(name, len(page), "shots")


def _sections(sec_dir, scene=None):
    if os.path.isfile(sec_dir):
        index = sec_dir
    else:
        js = sorted(f for f in os.listdir(sec_dir) if f.endswith(".json") and (scene is None or f == scene + ".json"))
        if not js:
            sys.exit("no <Scene>.json in " + sec_dir + " (render with --save_sections)")
        index = os.path.join(sec_dir, js[0])
    with open(index, encoding="utf8") as f:
        return json.load(f)


def cmd_voice(sec_dir, voice_dir, out, lead=0.0, sr=48000):
    """每段配音放到它那个镜头开始的时刻（可再加 lead 秒），拼成一条和整段 mp4 等长的 wav。"""
    import av
    import wave
    import numpy as np
    secs = _sections(sec_dir)
    total = sum(float(s["duration"]) for s in secs)
    track = np.zeros(int(round(total * sr)) + sr, dtype=np.float32)
    t, placed = 0.0, []
    files = {os.path.splitext(f)[0]: f for f in os.listdir(voice_dir)}
    for s in secs:
        name, dur = s["name"], float(s["duration"])
        if name in files:
            c = av.open(os.path.join(voice_dir, files[name]))
            rs = av.AudioResampler(format="flt", layout="mono", rate=sr)
            chunks = []
            for fr in c.decode(audio=0):
                for o in rs.resample(fr):
                    chunks.append(o.to_ndarray().reshape(-1))
            for o in rs.resample(None):
                chunks.append(o.to_ndarray().reshape(-1))
            c.close()
            x = np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
            i0 = int(round((t + lead) * sr))
            n = min(len(x), len(track) - i0)
            track[i0:i0 + n] += x[:n]
            placed.append((name, t + lead, len(x) / sr, dur))
        t += dur
    track = track[:int(round(total * sr))]
    pcm = (np.clip(track, -1, 1) * 32767).astype("<i2")
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm.tobytes())
    print("shot   at(s)   voice(s)  shot(s)")
    for name, at, vd, sd in placed:
        flag = "  voice runs past the shot" if vd > sd + 0.01 else ""
        print(f"{name:<6} {at:6.2f}  {vd:7.2f}  {sd:7.2f}{flag}")
    print("->", out, f"{total:.2f} s")


def cmd_estimate(script, out, cps=4.5, pad=0.4):
    """还没有配音时，按讲解稿的字数估每个镜头的时长。讲解稿里以镜号开头的行（如“S03　……”）算作该镜头的旁白。"""
    import re
    t = {}
    with open(script, encoding="utf8") as f:
        for line in f:
            m = re.match(r"^\s*([A-Z]{1,3}-?S\d+|S\d+)\s+(.+)$", line)     # 镜号前缀 1–3 个大写字母（A-S01、PH-S01）
            if not m:
                continue
            text = re.sub(r"[\s，。；、：“”‘’（）《》！？,.;:()!?\"'—-]", "", m.group(2))
            t[m.group(1)] = t.get(m.group(1), 0.0) + len(text) / cps
    t = {k: round(v + pad, 2) for k, v in t.items()}
    with open(out, "w", encoding="utf8") as f:
        json.dump(t, f, ensure_ascii=False, indent=1)
    for k, v in t.items():
        print(k, v)
    print("->", out, f"total {sum(t.values()):.1f} s at {cps} chars/s")


def cmd_timing(voice_dir, out, pad=0.4):
    import av
    t = {}
    for f in sorted(os.listdir(voice_dir)):
        sid, ext = os.path.splitext(f)
        if ext.lower() not in (".mp3", ".wav", ".m4a", ".aac", ".flac"):
            continue
        c = av.open(os.path.join(voice_dir, f))
        dur = float(c.duration) / 1e6 if c.duration else 0.0
        c.close()
        t[sid] = round(dur + pad, 2)
    with open(out, "w", encoding="utf8") as f:
        json.dump(t, f, ensure_ascii=False, indent=1)
    for k, v in t.items():
        print(k, v)
    print("->", out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["sheet"] and len(a) >= 3:
        cmd_sheet(a[1], a[2], a[3] if len(a) > 3 else None)
    elif a[:1] == ["timing"] and len(a) >= 3:
        pad = float(a[a.index("--pad") + 1]) if "--pad" in a else 0.4
        cmd_timing(a[1], a[2], pad)
    elif a[:1] == ["estimate"] and len(a) >= 3:
        cps = float(a[a.index("--cps") + 1]) if "--cps" in a else 4.5
        cmd_estimate(a[1], a[2], cps)
    elif a[:1] == ["voice"] and len(a) >= 4:
        lead = float(a[a.index("--lead") + 1]) if "--lead" in a else 0.0
        cmd_voice(a[1], a[2], a[3], lead)
    else:
        print(__doc__)
