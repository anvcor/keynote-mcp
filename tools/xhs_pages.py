"""把视频文稿 docx 排成小红书图文（竖版长图），见 图文发布.md。

用法:
  python tools/xhs_pages.py 文稿.docx 输出目录 --cover 封面.png --title "星曜35APO" "｜光学设计" "及实拍讨论" \
         [--notes 3] [--chapters 镜头外观,光学设计,实拍样张,结尾] [--number] [--font NotoSansSC-VF.ttf]

版式照作者的《MTF，自己算？｜Lens Bench网页镜头仿真》：
- 每张 1440×1920（3:4）。12-06 实测：网页端新发的 3:5、2:3 帖子在 App 里都被放进 3:4 的框、左右留黑
  （公开、长正文、带话题都一样），只有 09-25 的 Lens Bench（3:5）还能铺满。--ratio 宽:高 可出别的比例，宽固定 1440。
- 深色底 #111111，左右 / 上边距 96（1080 宽设计稿里是 72），配图通栏不跨页；正文 #CCCCCC 约 58 px，行距 98，
  两端对齐（英文多的行改左对齐，不拉大空），标点避头；段落连续往下排，句子可以跨页断开。
- 章节标题（docx 的标题样式或 --chapters 列出的行）另起一页；--number 给前几章加「一 二 三」。
- 第一段文字是文稿名，不排进正文。
- 一篇最多 18 张图：正文按 --notes 篇拆，每篇 ≤17 页 + 1 张封面；在所有可行切法里优先切在章节开头，其次各篇页数接近。
  每篇封面 = 顶部横线 + 大标题（每行垫深灰底条，最后一行加（上）（中）（下））+ 视频封面图。
输出: 输出目录/part1/01.png …（01 是封面），按文件名顺序上传。
"""
import argparse, io, itertools, os, re
import docx
from PIL import Image, ImageDraw, ImageFont

ap = argparse.ArgumentParser()
ap.add_argument("docx"); ap.add_argument("out")
ap.add_argument("--cover", required=True)
ap.add_argument("--title", nargs="+", required=True, help="封面标题，每个参数一行")
ap.add_argument("--notes", type=int, default=0, help="拆成几篇；0 = 自动（最少篇数）")
ap.add_argument("--chapters", default="", help="当作章节标题的行（逗号分隔），docx 标题样式会自动识别")
ap.add_argument("--number", action="store_true", help="章节名前加 一 二 三…（名为「结尾」「总结」的不加）")
ap.add_argument("--font", default=r"C:\Windows\Fonts\NotoSansSC-VF.ttf",
                help="字体文件；.ttc 用「路径:序号」选字重，如 Hiragino Sans GB.ttc:0")
ap.add_argument("--font-bold", help="封面大标题的字体（不给就用 --font 的 Bold 可变轴）")
ap.add_argument("--ratio", default="3:4", help="宽:高，默认 3:4；如 2:3 / 3:5，宽固定 1440")
a = ap.parse_args()
MAC_FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
if not os.path.exists(a.font.rsplit(":", 1)[0] if re.search(r"\.tt[cf]:\d+$", a.font) else a.font) and os.path.exists(MAC_FONT):
    a.font, a.font_bold = MAC_FONT + ":0", a.font_bold or MAC_FONT + ":2"   # Mac 没有 Noto Sans SC：冬青黑体 W3 / W6

K = 4 / 3
RW, RH = (float(x) for x in a.ratio.split(":"))
W, H = round(1080 * K), round(1080 * RH / RW * K)
BG, FG, HEAD_FG = (17, 17, 17), (204, 204, 204), (235, 235, 235)
M = round(72 * K)
BOTTOM = H - round(68 * K)
CW = W - 2 * M
FS, LH = round(44 * K), round(73.5 * K)
GAP_IMG, GAP_PARA = round(50 * K), round(46 * K)
MAX_IMAGES = 18
NO_START = set("，。、；：？！）」』》”’…—·%,.;:!?)")
NO_END = set("（「『《“‘(")
CN_NUM = "一二三四五六七八九十"


def font(sz, weight="Regular"):
    spec = a.font_bold if weight == "Bold" and a.font_bold else a.font
    path, idx = spec.rsplit(":", 1) if re.search(r"\.tt[cf]:\d+$", spec) else (spec, 0)
    f = ImageFont.truetype(path, sz, index=int(idx))
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


F_BODY = font(FS)
D0 = ImageDraw.Draw(Image.new("RGB", (1, 1)))


def tokens(text):
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9./°%+]*-?|\s|.", text)


def wrap(text):
    lines, cur = [], []
    for t in tokens(text):
        if cur and D0.textlength("".join(cur) + t, font=F_BODY) > CW:
            if t in NO_START or cur[-1] in NO_END:
                carry = [cur.pop()]
                lines.append(cur); cur = carry + [t]
            else:
                lines.append(cur); cur = [] if t.isspace() else [t]
        else:
            cur.append(t)
    if cur:
        lines.append(cur)
    return lines


def draw_line(d, toks, y, justify, fill):
    toks = list(toks)
    while toks and toks[-1].isspace():
        toks.pop()
    w = [d.textlength(t, font=F_BODY) for t in toks]
    extra = (CW - sum(w)) / (len(toks) - 1) if justify and len(toks) > 1 else 0
    if extra > FS * 0.12:
        extra = 0
    x = M
    for t, tw in zip(toks, w):
        d.text((x, y), t, font=F_BODY, fill=fill)
        x += tw + extra


# ---- docx -> 块 ----
heads = {h.strip() for h in a.chapters.split(",") if h.strip()}
doc = docx.Document(a.docx)
items, seen_title, chap_no = [], False, 0
for p in doc.paragraphs:
    for blip in p._p.xpath(".//a:blip"):
        rid = blip.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
        items.append(("img", doc.part.related_parts[rid].blob))
        items.append(("gap", GAP_IMG))
    t = p.text.strip()
    if not t:
        continue
    style = p.style.name if p.style is not None else ""
    if not seen_title:
        seen_title = True
        continue
    if t in heads or style.startswith("Heading") or style.startswith("标题"):
        label = t
        if a.number and t not in ("结尾", "总结", "后记"):
            label = CN_NUM[chap_no] + " " + t; chap_no += 1
        items += [("chapter", t), ("line", tokens(label), False, HEAD_FG), ("gap", GAP_PARA)]
        continue
    ls = wrap(t)
    items += [("line", l, i < len(ls) - 1, FG) for i, l in enumerate(ls)]
    items.append(("gap", GAP_PARA))


def img_h(blob):
    im = Image.open(io.BytesIO(blob))
    return round(CW * im.height / im.width)


def height(it):
    return {"img": lambda: img_h(it[1]), "line": lambda: LH, "gap": lambda: it[1]}.get(it[0], lambda: 0)()


pages, cur, y = [], [], M
for it in items:
    has = any(c[0][0] in ("img", "line") for c in cur)
    if it[0] == "gap":
        if cur:
            cur.append((it, y)); y += it[1]
        continue
    if it[0] == "chapter":
        if has:
            pages.append(cur); cur, y = [], M
        cur.append((it, y)); continue
    h = height(it)
    if y + h > BOTTOM and has:
        pages.append(cur); cur, y = [], M
    cur.append((it, y)); y += h
if cur:
    pages.append(cur)


def squeeze(prev, tail):
    """末页只剩一两行字时（《思锐AF24》最后一页只有「本就出完了。」），把它并回前一页：
    前一页的行距和段距一起收紧（图片不动），最多收 15%，收不下就保持原样。"""
    its = [it for it, _ in prev] + [it for it, _ in tail if it[0] != "chapter"]
    while its and its[-1][0] == "gap":
        its.pop()
    fixed = sum(height(it) for it in its if it[0] == "img")
    flex = sum(height(it) for it in its if it[0] != "img")
    f = (BOTTOM - M - fixed) / flex if flex else 1
    if f < 0.85:
        return None
    out, y = [], M
    for it in its:
        out.append((it, round(y))); y += height(it) * (1 if it[0] == "img" else min(f, 1))
    return out


last = pages[-1] if len(pages) > 1 else []
if last and not any(it[0] in ("img", "chapter") for it, _ in last) and sum(it[0] == "line" for it, _ in last) <= 2:
    merged = squeeze(pages[-2], last)
    if merged:
        pages[-2:] = [merged]
        print("末页只有", sum(it[0] == "line" for it, _ in last), "行，已并回前一页（行距收紧）")

n, cap = len(pages), MAX_IMAGES - 1
notes = a.notes or -(-n // cap)
chap = {i for i, p in enumerate(pages) if any(it[0] == "chapter" for it, _ in p)}
best = None
for cuts in itertools.combinations(range(1, n), notes - 1):
    b = (0,) + cuts + (n,)
    sizes = [b[i + 1] - b[i] for i in range(notes)]
    if max(sizes) > cap:
        continue
    score = (sum(c not in chap for c in cuts), max(sizes) - min(sizes))
    if best is None or score < best[0]:
        best = (score, b)
if not best:
    raise SystemExit(f"{n} 页正文排不进 {notes} 篇（每篇最多 {cap} 页正文）")
bounds = best[1]


def render_page(page):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    for it, y in page:
        if it[0] == "img":
            src = Image.open(io.BytesIO(it[1])).convert("RGB")
            im.paste(src.resize((CW, img_h(it[1])), Image.LANCZOS), (M, y))
        elif it[0] == "line":
            draw_line(d, it[1], y + round((LH - FS) * 0.32), it[2], it[3])
    return im


def render_cover(lines):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    off = (H - round(1440 * K)) // 2   # 比 3:4 高时整块下移居中（3:5 = 180，1080 宽设计稿），同 Lens Bench 那篇的封面
    d.rectangle((M, off + round(100 * K), W - M, off + round(104 * K)), fill=(84, 84, 84))
    ft = font(round(124 * K), "Bold")
    y = off + round(160 * K)
    for t in lines:
        tw = d.textlength(t, font=ft)
        base = y + round(118 * K)
        d.rectangle((M, base, min(W - M, M + tw + round(8 * K)), base + round(20 * K)), fill=(40, 40, 40))
        d.text((M, y), t, font=ft, fill=(236, 236, 236))
        y += round(168 * K)
    cov = Image.open(a.cover).convert("RGB")
    im.paste(cov.resize((CW, round(CW * cov.height / cov.width)), Image.LANCZOS), (M, y + round(30 * K)))
    return im


tags = {2: "上下", 3: "上中下"}.get(notes)
for k in range(notes):
    folder = os.path.join(a.out, f"part{k + 1}")
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder):
        if f.endswith(".png"):
            os.remove(os.path.join(folder, f))
    lines = list(a.title)
    if notes > 1:
        lines[-1] += f"（{tags[k] if tags else k + 1}）"
    render_cover(lines).save(os.path.join(folder, "01.png"), optimize=True)
    for i, p in enumerate(pages[bounds[k]:bounds[k + 1]], 2):
        render_page(p).save(os.path.join(folder, f"{i:02d}.png"), optimize=True)
    print(f"part{k + 1}: 正文第 {bounds[k] + 1}-{bounds[k + 1]} 页 + 封面 = {bounds[k + 1] - bounds[k] + 1} 张")
print("正文共", n, "页")
