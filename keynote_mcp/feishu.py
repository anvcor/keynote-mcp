"""Feishu (Lark) docx  <->  文稿.md  <->  speaker notes, keyed by the 图N frame.

The author's loop is: the agent makes a slide and writes a paragraph, the author
rewrites the paragraph in the Feishu doc. Before this module the three copies
(Feishu, 文稿.md, notes) drifted apart. Here Feishu is the source of truth for the
text; the deck stays the source of truth for figures.

Reading the doc
---------------
The agent opens the Feishu tab with whatever browser tool it has (Claude in
Chrome, chrome-mcp-agent, ...) and runs ``page_js()`` there. The snippet reads the
editor's in-memory block model (``window.PageMain.blockManager.rootBlockModel``:
the whole doc at once, no scrolling, no export) and POSTs it to a receiver on
127.0.0.1 inside this server process, so the doc text never passes through the
agent's context. ``feishu_pull`` then aligns Feishu frames (image + following
text) to the 图N figures, reports what the author changed, and rewrites 文稿.md
and the notes.
"""
import difflib
import http.server
import json
import os
import re
import secrets
import shutil
import threading
import time
from collections import Counter

from .pptx_info import ANIM_RE
from .script_md import parse as parse_script, tag_of

# --------------------------------------------------------------- receiver --

MAX_BODY = 30 * 1024 * 1024
FRESH_SECONDS = 15 * 60


class _Receiver:
    """Tiny HTTP endpoint on 127.0.0.1 that accepts the doc JSON from the page."""

    def __init__(self):
        self.token = secrets.token_hex(8)
        self.port = None
        self.server = None
        self.lock = threading.Lock()
        self.latest = None  # (received_at, payload)
        self.consumed_at = 0.0

    def start(self):
        if self.server is not None:
            return self
        rec = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _cors(self):
                origin = self.headers.get("Origin") or "*"
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "content-type")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Access-Control-Max-Age", "600")

            def do_OPTIONS(self):  # CORS / private-network preflight
                self.send_response(204)
                self._cors()
                self.end_headers()

            def do_POST(self):
                ok, msg = False, ""
                try:
                    if ("token=" + rec.token) not in (self.path or ""):
                        raise PermissionError("bad token")
                    n = int(self.headers.get("Content-Length") or 0)
                    if not 0 < n <= MAX_BODY:
                        raise ValueError("bad length %d" % n)
                    data = json.loads(self.rfile.read(n).decode("utf-8"))
                    if not isinstance(data, dict) or data.get("kind") != "feishu-docx":
                        raise ValueError("not a feishu-docx payload")
                    with rec.lock:
                        rec.latest = (time.time(), data)
                    ok, msg = True, "已收到飞书文档《%s》，%d 个块。下一步调用 feishu_pull。" % (
                        data.get("title") or "", len(data.get("blocks") or []))
                except Exception as e:  # report to the page, never crash the server
                    msg = "接收失败：%s" % e
                body = json.dumps({"ok": ok, "message": msg}, ensure_ascii=False).encode("utf-8")
                self.send_response(200 if ok else 400)
                self._cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):  # keep the MCP stderr quiet
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, name="feishu-receiver", daemon=True).start()
        return self

    def take_fresh(self):
        """The newest payload that was not used yet and is less than FRESH_SECONDS old."""
        with self.lock:
            if not self.latest:
                return None
            at, data = self.latest
            if at <= self.consumed_at or time.time() - at > FRESH_SECONDS:
                return None
            self.consumed_at = at
            return at, data


_RECEIVER = _Receiver()

PAGE_JS = r"""await (async () => {
  const PORT = __PORT__, TOKEN = '__TOKEN__';
  for (let k = 0; k < 20 && !(window.PageMain && window.PageMain.blockManager && window.PageMain.blockManager.rootBlockModel); k++) await new Promise((r) => setTimeout(r, 500));
  const pm = window.PageMain;
  const root = pm && pm.blockManager && pm.blockManager.rootBlockModel;
  if (!root) return 'ERR：这不是飞书新版文档（docx）页面，或页面还没加载完';
  const zt = (b) => { try { const t = b.zoneState && b.zoneState.allText; return typeof t === 'string' ? t.replace(/\n$/, '') : null; } catch (e) { return null; } };
  const walk = (b) => {
    const o = { type: b.type };
    const t = zt(b); if (t != null) o.text = t;
    const s = b.snapshot || {};
    if (s.align) o.align = s.align;
    if (b.type === 'image') { const im = s.image || {}; o.image = { name: im.name || '', w: im.width || 0, h: im.height || 0, token: im.token || '' }; }
    if (b.children && b.children.length) o.children = b.children.map(walk);
    return o;
  };
  const data = { kind: 'feishu-docx', url: location.href, title: zt(root) || document.title, read_at: new Date().toISOString(), blocks: root.children.map(walk) };
  try {
    const r = await fetch('http://127.0.0.1:' + PORT + '/feishu?token=' + TOKEN, { method: 'POST', headers: { 'Content-Type': 'text/plain;charset=UTF-8' }, body: JSON.stringify(data) });
    const j = await r.json();
    return (j.ok ? 'OK：' : 'ERR：') + j.message;
  } catch (e) { return 'ERR：连不上本机接收端（' + e + '）。keynote 服务可能重启过，重新调用 feishu_pull 取新的脚本。'; }
})()"""


def page_js():
    r = _RECEIVER.start()
    return PAGE_JS.replace("__PORT__", str(r.port)).replace("__TOKEN__", r.token)


# ------------------------------------------------------------ text helpers --

_ZW = re.compile(r"[​-‏⁠-⁤﻿]")
_WS = re.compile(r"\s+")


def norm(s):
    return _WS.sub("", _ZW.sub("", s or ""))


def _grams(s):
    return Counter(s[i:i + 2] for i in range(len(s) - 1)) if len(s) > 1 else Counter(s)


def sim(ga, gb):
    """Overlap of character bigrams relative to the shorter text (fast, works for Chinese).

    The author mostly shortens paragraphs, so a cut-down version still scores high."""
    na, nb = sum(ga.values()), sum(gb.values())
    if not na or not nb:
        return 0.0
    return sum((ga & gb).values()) / min(na, nb)


def short_diff(old, new, max_ops=6, width=28):
    """A few 「删 / 增 / 改」 lines describing how old became new."""
    a, b = norm(old), norm(new)
    ops = [op for op in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op[0] != "equal"]
    cut = lambda s: s if len(s) <= width else s[:width // 2] + "…" + s[-(width // 2):]
    out = []
    for tag, i1, i2, j1, j2 in ops[:max_ops]:
        if tag == "delete":
            out.append("删「%s」" % cut(a[i1:i2]))
        elif tag == "insert":
            out.append("增「%s」" % cut(b[j1:j2]))
        else:
            out.append("改「%s」→「%s」" % (cut(a[i1:i2]), cut(b[j1:j2])))
    if len(ops) > max_ops:
        out.append("……共 %d 处" % len(ops))
    return out


# ------------------------------------------------------------- doc → frames --

TEXT_TYPES = {"text", "bullet", "ordered", "todo", "quote", "code", "callout", "quote_container"}
# Only names written by keynote-mcp itself count as a figure id. The author's own export
# names are not reliable (in 美科MIX三剑客 fig06.png is 图7), so they are ignored.
FIG_NAME_RE = re.compile(r"^kmcp-fig-(\d+[a-z]?)\.(?:png|jpe?g|webp)$", re.I)


def _text_of(b):
    if b.get("text"):
        return b["text"]
    kids = [_text_of(k) for k in b.get("children") or []]
    return "\n".join(k for k in kids if k)


def doc_items(blocks):
    """Feishu top-level blocks -> ordered items.

    ``{"kind": "section", "title"}`` for headings;
    ``{"kind": "frame", "images": [...], "paras": [...]}`` for an image (or several images
    in a row) and the text blocks after it. Text before the first image, or right after a
    heading, becomes a frame without images.
    """
    items, cur, skipped = [], None, Counter()
    for b in blocks:
        t = b.get("type") or ""
        if t.startswith("heading"):
            title = (b.get("text") or "").strip()
            if title:
                items.append({"kind": "section", "title": title, "level": t})
            cur = None
        elif t == "image":
            im = b.get("image") or {}
            if cur is not None and cur["images"] and not cur["paras"]:
                cur["images"].append(im)  # several images, then one paragraph: one frame
            else:
                cur = {"kind": "frame", "images": [im], "paras": []}
                items.append(cur)
        elif t in TEXT_TYPES or b.get("text") is not None:
            txt = _text_of(b).strip()
            if not txt:
                continue
            if cur is None:
                cur = {"kind": "frame", "images": [], "paras": []}
                items.append(cur)
            cur["paras"].append(txt)
        else:
            skipped[t] += 1
    for i, it in enumerate(x for x in items if x["kind"] == "frame"):
        it["index"] = i + 1
        it["text"] = "\n".join(it["paras"])
        names = [FIG_NAME_RE.match(im.get("name") or "") for im in it["images"]]
        it["named_fig"] = next((m.group(1).lower() for m in names if m), None)
    return items, dict(skipped)


# ------------------------------------------------------------- reference --

def deck_figures(notes):
    """notes: list of slide notes (index 0 = slide 1) -> ordered {fig: [slides]} and bodies."""
    order, slides, body = [], {}, {}
    for i, nt in enumerate(notes, 1):
        f = tag_of(nt)
        if not f:
            continue
        f = f.lower()
        if f not in slides:
            order.append(f)
            slides[f] = []
        slides[f].append(i)
        lines = (nt or "").splitlines()
        text = "\n".join(l for l in lines[1:] if l.strip() and not ANIM_RE.match(l))
        if len(norm(text)) > len(norm(body.get(f, ""))):
            body[f] = text
    return order, slides, body


def merged_order(deck_order, script_order):
    """Deck order first; figures only in 文稿.md go after their predecessor there."""
    seq = list(deck_order)
    last = None
    for f in script_order:
        if f in seq:
            last = f
            continue
        pos = seq.index(last) + 1 if last in seq else 0
        seq.insert(pos, f)
        last = f
    return seq


GAP = -0.4


def align(frames, refs, ref_text, assign=None):
    """Global alignment of Feishu frames to reference figures.

    A pair scores 1.2·(overlap − 0.3), plus 0.1 for a frame with an image: unrelated text
    costs a little, a rewrite of the same paragraph still gains. Skipping a frame or a
    figure costs GAP, so the order is kept unless shifting by one makes later frames
    match their text again (a frame added or deleted in Feishu).
    Returns a list of (frame or None, fig or None) in document order.
    """
    assign = {str(k): str(v).lower() for k, v in (assign or {}).items()}
    fg = [_grams(norm(f["text"])) for f in frames]
    rg = {g: [_grams(norm(t)) for t in ref_text.get(g, []) if t] for g in refs}
    n, m = len(frames), len(refs)
    NEG = float("-inf")

    def score(i, j):
        f, g = frames[i], refs[j]
        forced = assign.get(str(f["index"])) or f.get("named_fig")
        if forced:
            return 3.0 if forced == g else NEG
        s = max([sim(fg[i], x) for x in rg[g]] or [0.0])
        return 1.2 * (s - 0.3) + (0.1 if f["images"] else 0.0)

    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    bt = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0], bt[i][0] = dp[i - 1][0] + GAP, "f"
    for j in range(1, m + 1):
        dp[0][j], bt[0][j] = dp[0][j - 1] + GAP, "r"
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best, how = dp[i - 1][j - 1] + score(i - 1, j - 1), "d"
            if dp[i - 1][j] + GAP > best:
                best, how = dp[i - 1][j] + GAP, "f"
            if dp[i][j - 1] + GAP > best:
                best, how = dp[i][j - 1] + GAP, "r"
            dp[i][j], bt[i][j] = best, how
    path, i, j = [], n, m
    while i or j:
        how = bt[i][j]
        if how == "d":
            path.append((frames[i - 1], refs[j - 1]))
            i, j = i - 1, j - 1
        elif how == "f":
            path.append((frames[i - 1], None))
            i -= 1
        else:
            path.append((None, refs[j - 1]))
            j -= 1
    path.reverse()
    return path


# ------------------------------------------------------------- 文稿.md --

def _caption_from_notes(nt):
    first = (nt or "").splitlines()[0] if nt else ""
    m = re.match(r"^\s*[\[【]\s*图\s*[0-9]+[a-zA-Z]?\s*(?:[（(][^）)]*[）)])?\s*[：:]\s*(.*?)\s*[\]】]\s*$", first)
    return m.group(1) if m else ""


def render_script(title, seq):
    """seq: list of ("section", title) / ("fig", fig, caption, text) / ("pending", label, text) / ("orphan", text)."""
    out = ["# %s" % title, ""]
    for it in seq:
        if it[0] == "section":
            out += ["## %s" % it[1], ""]
        elif it[0] == "fig":
            _k, fig, cap, text = it
            out.append("[图%s：%s]" % (fig, cap) if cap else "[图%s]" % fig)
            out.append("")
            for p in text.split("\n"):
                if p.strip():
                    out += [p.strip(), ""]
        elif it[0] == "pending":
            out += ["[图?：%s]" % it[1], ""]
            for p in it[2].split("\n"):
                if p.strip():
                    out += [p.strip(), ""]
        else:
            for p in it[1].split("\n"):
                if p.strip():
                    out += [p.strip(), ""]
    return "\n".join(out).rstrip() + "\n"


# ------------------------------------------------------------- handlers --

def _script_path(ctx, a):
    sp = a.get("script_path")
    if not sp:
        raise ValueError("要给 script_path：课题文件夹里的 文稿.md")
    sp = os.path.normpath(ctx.cfg.to_local(sp))
    if not os.path.isfile(sp):
        raise ValueError("找不到文稿：%s" % sp)
    return sp


def _read_script(sp):
    with open(sp, "r", encoding="utf-8-sig") as f:
        return parse_script(f.read())


def _snap_dir(sp):
    return os.path.join(os.path.dirname(sp), "feishu")


def _notes_or_none(read_notes, ctx, document):
    try:
        return read_notes(ctx, document), None
    except Exception as e:
        return (None, []), "读不到文稿备注（%s），只处理 文稿.md。" % e


def analyze(sp, payload, notes, assign=None):
    """Parse 文稿.md, the deck notes and the Feishu doc, and align Feishu frames to 图N."""
    parsed = _read_script(sp)
    md = {f["fig"].lower(): f for f in parsed["figures"]}
    d_order, d_slides, d_body = deck_figures(notes or [])
    refs = merged_order(d_order, [f["fig"].lower() for f in parsed["figures"]])
    ref_text = {g: [md[g]["text"] if g in md else "", d_body.get(g, "")] for g in refs}
    items, skipped = doc_items(payload.get("blocks") or [])
    frames = [it for it in items if it["kind"] == "frame"]
    path = align(frames, refs, ref_text, assign)
    return {"parsed": parsed, "md": md, "d_order": d_order, "d_slides": d_slides, "d_body": d_body,
            "refs": refs, "items": items, "skipped": skipped, "frames": frames, "path": path}


def build(sp, payload, notes, assign=None):
    """Pure part of feishu_pull: returns (report, new_script_text, notes_changes)."""
    A = analyze(sp, payload, notes, assign)
    parsed, md, d_order, d_slides, d_body = A["parsed"], A["md"], A["d_order"], A["d_slides"], A["d_body"]
    items, skipped, frames, path = A["items"], A["skipped"], A["frames"], A["path"]
    fig_of = {id(f): g for f, g in path if f is not None and g is not None}
    missing = [g for f, g in path if f is None]
    # figures Feishu does not have stay where the alignment put them: after the frame before them
    after, last = {}, None
    for f, g in path:
        if f is not None:
            last = id(f)
        else:
            after.setdefault(last, []).append(g)

    seq, report_changed, report_new, notes_changes = [], [], [], {}
    prev_fig = None

    def emit_fig(g, text):
        cap = md[g]["caption"] if g in md and md[g]["caption"] else ""
        if not cap and g in d_slides:
            cap = _caption_from_notes(notes[d_slides[g][0] - 1])
        seq.append(("fig", g, cap, text))

    def emit_missing(key):
        p = None
        for g in after.get(key, []):
            emit_fig(g, md[g]["text"] if g in md else d_body.get(g, ""))
            p = g
        return p

    prev_fig = emit_missing(None) or prev_fig
    for it in items:
        if it["kind"] == "section":
            seq.append(("section", it["title"]))
            continue
        g = fig_of.get(id(it))
        if g is None:
            if it["images"]:
                names = "、".join(im.get("name") or "?" for im in it["images"])
                seq.append(("pending", "飞书第 %d 帧，图片 %s，待编号" % (it["index"], names), it["text"]))
                report_new.append({"feishu_frame": it["index"], "images": names, "after_fig": prev_fig,
                                   "text_head": it["text"][:60]})
            else:
                seq.append(("orphan", it["text"]))
                report_new.append({"feishu_frame": it["index"], "images": None, "after_fig": prev_fig,
                                   "text_head": it["text"][:60], "note": "没有图片的段落"})
            prev_fig = emit_missing(id(it)) or prev_fig
            continue
        new_text = it["text"]
        emit_fig(g, new_text)
        old_md = md[g]["text"] if g in md else ""
        if norm(old_md) != norm(new_text):
            report_changed.append({"fig": g, "slides": d_slides.get(g, []),
                                   "chars": "%d→%d" % (len(norm(old_md)), len(norm(new_text))),
                                   "diff": short_diff(old_md, new_text)})
        # notes: paragraph goes on the slide that already holds this figure's paragraph
        if g in d_slides:
            slides = d_slides[g]
            target = max(slides, key=lambda s: (len(norm("\n".join((notes[s - 1] or "").splitlines()[1:]))), -s))
            cur = notes[target - 1] or ""
            lines = cur.splitlines()
            tag_line = lines[0] if lines and tag_of(lines[0]) else ("[图%s：%s]" % (g, md[g]["caption"]) if g in md and md[g]["caption"] else "[图%s]" % g)
            anim = [l for l in lines[1:] if ANIM_RE.match(l)]
            want = "\n".join([tag_line, new_text] + anim)
            if norm(want) != norm(cur):
                notes_changes[target] = want
        prev_fig = emit_missing(id(it)) or g

    title = parsed["title"] or payload.get("title") or "文稿"
    text = render_script(title, seq)
    report = {
        "feishu": {"title": payload.get("title"), "url": payload.get("url"), "read_at": payload.get("read_at"),
                   "frames": len(frames), "sections": sum(1 for it in items if it["kind"] == "section")},
        "figures": {"deck": len(d_order), "script": len(md), "aligned": len(fig_of)},
        "author_edits": report_changed,
        "not_in_feishu": [{"fig": g, "slides": d_slides.get(g, [])} for g in missing],
        "new_in_feishu": report_new,
        "notes_to_update": sorted(notes_changes),
    }
    if skipped:
        report["feishu_skipped_blocks"] = skipped
    return report, text, notes_changes


def make_handlers(read_notes, write_notes):
    """read_notes(ctx, document) -> (deck_label, [notes per slide]);
    write_notes(ctx, document, {slide: text}) -> None (marks the deck for autosave)."""

    def h_feishu_pull(ctx, a):
        sp = _script_path(ctx, a)
        snap_dir = _snap_dir(sp)
        payload = None
        if a.get("snapshot"):
            p = os.path.normpath(ctx.cfg.to_local(a["snapshot"]))
            with open(p, "r", encoding="utf-8") as f:
                payload = json.load(f)
            src = p
        else:
            got = _RECEIVER.start().take_fresh()
            if not got:
                return {"step": "run_page_js",
                        "how": "在作者的飞书文档标签页里，用你的浏览器工具执行下面的 js（javascript_tool 一类）。"
                               "它把整篇文档发回本机，返回「OK：已收到…」后再调用一次 feishu_pull（参数不变）。"
                               "这段 js 在本服务进程运行期间一直有效，可以重复使用。",
                        "js": page_js()}
            at, payload = got
            src = "page@" + time.strftime("%H:%M:%S", time.localtime(at))
        (deck, notes), warn = _notes_or_none(read_notes, ctx, a.get("document"))
        report, text, notes_changes = build(sp, payload, notes, a.get("assign"))
        report["source"] = src
        if deck:
            report["deck"] = deck
        if warn:
            report["warning"] = warn
        # keep the raw doc next to the script (history + latest)
        if ctx.cfg.in_roots(snap_dir):
            os.makedirs(snap_dir, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            with open(os.path.join(snap_dir, "doc_latest.json"), "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            report["snapshot"] = os.path.join(snap_dir, "doc_latest.json")
        if a.get("dry_run"):
            report["dry_run"] = True
            return report
        ctx.cfg.check_writable(sp)
        with open(sp, "r", encoding="utf-8-sig") as f:
            old = f.read()
        applied = {}
        if old != text:
            os.makedirs(os.path.join(snap_dir, "history"), exist_ok=True)
            bak = os.path.join(snap_dir, "history", "script_%s.md" % time.strftime("%Y%m%d_%H%M%S"))
            shutil.copy2(sp, bak)
            with open(sp, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            applied["script"] = sp
            applied["script_backup"] = bak
        else:
            applied["script"] = "没有变化"
        if notes_changes and deck:
            write_notes(ctx, a.get("document"), notes_changes)
            applied["notes_written"] = sorted(notes_changes)
        report["applied"] = applied
        if report["new_in_feishu"]:
            report["next"] = ("飞书里有没对上图号的帧，文稿.md 里先记成 [图?：…]。给它们定图号（做页、写备注第一行 [图N：…]）后，"
                              "再调用 feishu_pull，或传 assign={\"飞书帧号\": \"图号\"}。")
        return report

    def h_frame_status(ctx, a):
        sp = _script_path(ctx, a)
        parsed = _read_script(sp)
        md = {f["fig"].lower(): f for f in parsed["figures"]}
        (deck, notes), warn = _notes_or_none(read_notes, ctx, a.get("document"))
        d_order, d_slides, d_body = deck_figures(notes or [])
        snap = os.path.join(_snap_dir(sp), "doc_latest.json")
        fs_text, snap_info = {}, None
        if os.path.isfile(snap):
            with open(snap, "r", encoding="utf-8") as f:
                payload = json.load(f)
            for fr, g in analyze(sp, payload, notes)["path"]:
                if fr is not None and g is not None:
                    fs_text[g] = (fr["text"], "、".join(im.get("name") or "?" for im in fr["images"]))
            age = time.time() - os.path.getmtime(snap)
            snap_info = {"read_at": payload.get("read_at"), "age_minutes": round(age / 60, 1)}
        rows, problems = [], []
        for g in merged_order(d_order, [f["fig"].lower() for f in parsed["figures"]]):
            m = norm(md[g]["text"]) if g in md else None
            n_ = norm(d_body.get(g, "")) if g in d_slides else None
            fs = norm(fs_text[g][0]) if g in fs_text else None
            row = {"fig": g, "slides": d_slides.get(g, [])}
            flags = []
            if g not in md:
                flags.append("文稿.md 里没有")
            if g not in d_slides:
                flags.append("PPT 里没有带 [图%s] 的页" % g)
            if snap_info is not None and g not in fs_text:
                flags.append("飞书里没有")
            if fs is not None and m is not None and fs != m:
                flags.append("文稿.md≠飞书")
            if fs is not None and n_ is not None and fs != n_:
                flags.append("备注≠飞书")
            if fs is None and m is not None and n_ is not None and m != n_:
                flags.append("备注≠文稿.md")
            if flags:
                row["flags"] = flags
            if g in fs_text and not FIG_NAME_RE.match(fs_text[g][1].split("、")[0] or ""):
                row["feishu_image"] = fs_text[g][1]
            rows.append(row)
        # deck order vs script order
        so = [f["fig"].lower() for f in parsed["figures"] if f["fig"].lower() in d_slides]
        do = [g for g in d_order if g in md]
        if so != do:
            problems.append("PPT 里图号的先后和 文稿.md 不一致")
        dup = [g for g, ss in d_slides.items() if len(ss) > 1]
        r = {"script": sp, "deck": deck, "feishu_snapshot": snap_info or "还没有拉取过飞书（先 feishu_pull）",
             "in_sync": sum(1 for x in rows if "flags" not in x), "figures": len(rows),
             "frames": rows if a.get("all") else [x for x in rows if "flags" in x],
             "multi_slide_figures": {g: d_slides[g] for g in dup}}
        if problems:
            r["problems"] = problems
        if warn:
            r["warning"] = warn
        if not a.get("all"):
            r["map"] = " ".join("%s:%s" % (g, ",".join(map(str, d_slides.get(g, [])) or "-")) for g in [x["fig"] for x in rows])
        return r

    return h_feishu_pull, h_frame_status


def tool_specs(schema, doc_prop):
    """(name, description, input schema) for the two tools; the backend adds its handlers."""
    return [
        ("feishu_pull",
         "把作者在飞书里改过的现稿同步回本地：飞书为准，按图N 对帧，重写 文稿.md（旧版备份到 feishu/history/）和对应页的演讲者备注"
         "（备注第一行 [图N…] 和 [动画] 行保留），并报告作者改了哪几帧、怎么改的。每写下一帧之前先调一次。"
         "第一次调用返回一段 js：在作者的飞书文档标签页里用你的浏览器工具执行它（它读飞书编辑器内存里的整篇文档，发回本机，不经过你的上下文），"
         "返回 OK 后再调用一次 feishu_pull。飞书里新加、没对上图号的帧写成 [图?：…]，定了图号后用 assign 指定。",
         schema({"script_path": {"type": "string", "description": "课题文件夹里的 文稿.md"},
                 "document": doc_prop,
                 "dry_run": {"type": "boolean", "description": "只报告，不写 文稿.md 和备注"},
                 "assign": {"type": "object", "description": "把飞书第 k 帧指定为某个图号，如 {\"25\": \"24\"}（帧号见 new_in_feishu）"},
                 "snapshot": {"type": "string", "description": "改用一个已保存的飞书 JSON（feishu/doc_latest.json 的格式），不经过浏览器"}},
                ["script_path"])),
        ("frame_status",
         "对账：逐个图N 列出 PPT 页号、文稿.md、演讲者备注和上一次拉取的飞书现稿是否一致（只读，不用浏览器）。"
         "默认只列有问题的帧，再给一行「图号:页号」对照（代替手写的页码表）；all=true 列出全部。",
         schema({"script_path": {"type": "string", "description": "课题文件夹里的 文稿.md"},
                 "document": doc_prop, "all": {"type": "boolean"}}, ["script_path"])),
    ]
