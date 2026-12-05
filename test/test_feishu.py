"""Unit tests for keynote_mcp/feishu.py (no browser, no PowerPoint): python test/test_feishu.py"""
import json
import os
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from keynote_mcp import feishu  # noqa: E402
from keynote_mcp.config import Config  # noqa: E402
from keynote_mcp.script_md import parse  # noqa: E402

SCRIPT = """# 测试稿

[图1：开场产品页]

第一段，介绍三支镜头的发布时间和定位，这里写得比较长，作者后面会删短。

## 一 结构

[图2：结构图]

第二段，结构为十四片十组，光阑位于前组之后，尾部有一组四片胶合和一片双面非球面。

[图3：对焦页]

第三段，单片负镜内对焦，向像方移动约八毫米。
"""


def img(name="image.png"):
    return {"type": "image", "image": {"name": name, "w": 1920, "h": 1080}}


def txt(s):
    return {"type": "text", "text": s}


def payload(blocks):
    return {"kind": "feishu-docx", "title": "测试稿", "url": "https://x.feishu.cn/wiki/abc", "blocks": blocks}


NOTES = [
    "",
    "[图1：开场产品页]\n第一段，介绍三支镜头的发布时间和定位，这里写得比较长，作者后面会删短。",
    "",
    "[图2（专利首页）：专利首页]",
    "[图2：结构图]\n第二段旧稿，结构为十四片十组。\n[动画] 光路线条描绘",
    "[图3：对焦页]\n第三段，单片负镜内对焦，向像方移动约八毫米。",
]


def run(blocks, notes=NOTES, assign=None, script=SCRIPT):
    d = tempfile.mkdtemp()
    sp = os.path.join(d, "文稿.md")
    with open(sp, "w", encoding="utf-8") as f:
        f.write(script)
    return feishu.build(sp, payload(blocks), notes, assign)


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("ok  ", msg)


# 1. author shortened 图1 and rewrote 图2 in Feishu; 图2 paragraph lives on slide 5, not 4
rep, text, chg = run([img(), txt("第一段，介绍三支镜头。"),
                      {"type": "heading1", "text": "一 结构"},
                      img(), txt("结构为十四片十组，尾部四胶合加非球面。"),
                      img(), txt("第三段，单片负镜内对焦，向像方移动约八毫米。")])
check(rep["figures"]["aligned"] == 3, "three frames aligned by order")
check([e["fig"] for e in rep["author_edits"]] == ["1", "2"], "author edits reported for 图1 and 图2")
check(sorted(chg) == [2, 5], "notes rewritten on slide 2 and on slide 5 (the slide that held 图2's paragraph)")
check(chg[5].startswith("[图2：结构图]") and chg[5].endswith("[动画] 光路线条描绘"), "tag line and [动画] line kept")
check("## 一 结构" in text and "[图2：结构图]\n\n结构为十四片十组" in text, "文稿.md rewritten with ## section and new 图2 text")

# 2. a frame the author added in Feishu (no number yet) and a figure not yet pasted into Feishu
rep, text, chg = run([img(), txt("第一段，介绍三支镜头的发布时间和定位，这里写得比较长，作者后面会删短。"),
                      img("my_new.png"), txt("作者自己加的一帧：实拍样张。"),
                      {"type": "heading1", "text": "一 结构"},
                      img(), txt("第二段，结构为十四片十组，光阑位于前组之后，尾部有一组四片胶合和一片双面非球面。")])
check([x["feishu_frame"] for x in rep["new_in_feishu"]] == [2], "new Feishu frame reported as frame 2")
check([x["fig"] for x in rep["not_in_feishu"]] == ["3"], "图3 reported as not in Feishu")
check("[图?：飞书第 2 帧" in text and "[图3：对焦页]" in text, "new frame written as [图?] and 图3 kept")
figs = parse(text)["figures"]
check([f["fig"] for f in figs] == ["1", "2", "3"] and "实拍样张" not in figs[0]["text"], "[图?] text does not leak into 图1")

# 3. assign gives the new frame a number; kmcp-fig names are binding
rep, text, chg = run([img(), txt("第一段。"), img("my_new.png"), txt("实拍样张。"), img("kmcp-fig-3.png"), txt("对焦。")],
                     assign={"2": "2"})
check(rep["figures"]["aligned"] == 3 and not rep["new_in_feishu"], "assign + kmcp-fig-3.png align every frame")

# 4. receiver round trip
js = feishu.page_js()
port, token = feishu._RECEIVER.port, feishu._RECEIVER.token
check("await (async" in js and str(port) in js and token in js, "page js carries port and token")
body = json.dumps(payload([img(), txt("a")]), ensure_ascii=False).encode("utf-8")
req = urllib.request.Request("http://127.0.0.1:%d/feishu?token=%s" % (port, token), data=body, method="POST",
                             headers={"Content-Type": "text/plain;charset=UTF-8", "Origin": "https://x.feishu.cn"})
with urllib.request.urlopen(req, timeout=5) as r:
    check(json.loads(r.read())["ok"] and r.headers["Access-Control-Allow-Origin"] == "https://x.feishu.cn", "receiver accepts the POST with CORS")
check(feishu._RECEIVER.take_fresh() is not None and feishu._RECEIVER.take_fresh() is None, "payload is used once")
bad = urllib.request.Request("http://127.0.0.1:%d/feishu?token=wrong" % port, data=body, method="POST")
try:
    urllib.request.urlopen(bad, timeout=5)
    check(False, "wrong token rejected")
except urllib.error.HTTPError as e:
    check(e.code == 400, "wrong token rejected")

# 5. handlers: dry run writes nothing; apply writes 文稿.md + notes; frame_status is clean afterwards
d = tempfile.mkdtemp()
sp = os.path.join(d, "文稿.md")
with open(sp, "w", encoding="utf-8") as f:
    f.write(SCRIPT)
snap = os.path.join(d, "doc.json")
with open(snap, "w", encoding="utf-8") as f:
    json.dump(payload([img(), txt("第一段，短了。"), {"type": "heading1", "text": "一 结构"}, img(), txt("结构。"),
                       img(), txt("第三段，单片负镜内对焦，向像方移动约八毫米。")]), f, ensure_ascii=False)
notes = list(NOTES)


def rd(ctx, doc):
    return "deck", list(notes)


def wr(ctx, doc, changes):
    for s, t in changes.items():
        notes[s - 1] = t


class Ctx:
    cfg = Config(roots=[d])


pull, status = feishu.make_handlers(rd, wr)
r = pull(Ctx(), {"script_path": sp, "snapshot": snap, "dry_run": True})
check(r["dry_run"] and open(sp, encoding="utf-8").read() == SCRIPT, "dry_run leaves 文稿.md alone")
r = pull(Ctx(), {"script_path": sp, "snapshot": snap})
check(os.path.isfile(r["applied"]["script_backup"]) and r["applied"]["notes_written"] == [2, 5], "apply backs up 文稿.md and writes notes")
s = status(Ctx(), {"script_path": sp})
check(s["in_sync"] == 3 and s["map"] == "1:2 2:4,5 3:6", "frame_status clean after pull, map 图:页")
r = pull(Ctx(), {"script_path": sp, "snapshot": snap})
check(r["applied"]["script"] == "没有变化" and "notes_written" not in r["applied"], "second pull is a no-op")
print("all feishu tests passed")
