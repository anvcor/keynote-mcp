"""把视频文稿 docx 做成小红书「长文」导入用的 docx，超字数就按章节拆篇（见 图文发布.md）。

用法: python tools/xhs_longform.py 文稿.docx 输出目录 [--chapters 镜头外观,光学设计] [--number]
                                   [--limit 9000] [--img-cost 0] [--width 1600] [--quality 84]

- 长文编辑器字数上限 10000。2026-12-10 改版后图片不再算字（美科MIX整篇 40 图显示 5,413 字），一般整篇一篇发完、
  不用这个脚本：直接导入 zhihu_docx.py 出的整篇 docx。正文本身超过约 9500 字时才用它拆。
  2026-12-06 时每张图约算 140 字（等于图片链接长度），那时要传 --img-cost 140。
  估算 = 汉字 / 标点各算 1、连续的英文数字算 1 + 每张图 --img-cost。编辑器的数比估算多：12-06 约 1.3%，
  12-10 美科MIX整篇估算 5118、编辑器 5,413（约 6%），所以默认按 9000 拆。
- 拆篇：先求最少篇数，再在所有切法里优先切在章节开头，其次各篇字数接近；章节切不开才切在段落之间（图跟着后面那段）。
- 配图转成 --width 宽的 JPEG；第一段（文稿名）去掉，标题在长文编辑器里单独填；章节用标题 1（导入后是 H1）。
输出: 输出目录/longform_1.docx …，打印每篇的图数和估算字数。
"""
import argparse, io, itertools, os, re
import docx
from docx.shared import Inches
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("out")
ap.add_argument("--chapters", default="", help="当作章节标题的行（逗号分隔），飞书导出的 docx 标题常常没有标题样式")
ap.add_argument("--number", action="store_true", help="章节名前加 一 二 三…（名为「结尾」「总结」的不加）")
ap.add_argument("--limit", type=int, default=9000, help="每篇估算字数上限（编辑器上限 10000，编辑器的数比估算多约 6%，留余量）")
ap.add_argument("--img-cost", type=int, default=0, help="每张图算多少字（12-10 起编辑器不算图片，0；旧规则 140）")
ap.add_argument("--width", type=int, default=1600); ap.add_argument("--quality", type=int, default=84)
a = ap.parse_args()
CN = "一二三四五六七八九十"
heads = {h.strip() for h in a.chapters.split(",") if h.strip()}


def count(t):
    return len(re.findall(r"[A-Za-z0-9.]+|[^\sA-Za-z0-9.]", t))


# ---- docx -> 块：("img", jpeg) / ("head", 文字) / ("para", 文字) ----
src = docx.Document(a.src)
items, first, k = [], True, 0
for p in src.paragraphs:
    for blip in p._p.xpath(".//a:blip"):
        blob = src.part.related_parts[blip.get(
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")].blob
        im = Image.open(io.BytesIO(blob)).convert("RGB")
        if im.width > a.width:
            im = im.resize((a.width, round(a.width * im.height / im.width)), Image.LANCZOS)
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=a.quality, optimize=True, progressive=True)
        items.append(("img", buf.getvalue()))
    t = p.text.strip()
    if not t:
        continue
    if first:
        first = False
        continue
    style = p.style.name if p.style is not None else ""
    if t in heads or style.startswith("Heading") or style.startswith("标题"):
        if a.number and t not in ("结尾", "总结", "后记"):
            t = CN[k] + " " + t; k += 1
        items.append(("head", t))
    else:
        items.append(("para", t))

cost = [a.img_cost if kind == "img" else count(v) for kind, v in items]
n_items = len(items)
# 可切的位置：章节标题前（优先）；段落之间（图归后面那段，所以切在图前或没有图的段落前）
chap_cuts = [i for i in range(1, n_items) if items[i][0] == "head"]
para_cuts = [i for i in range(1, n_items) if items[i][0] != "para" or items[i - 1][0] != "img"]


def part_sums(b):
    return [sum(cost[b[i]:b[i + 1]]) for i in range(len(b) - 1)]


def best_split(n):
    best = None
    for pool, penalty in ((chap_cuts, 0), (para_cuts, 1)):
        for cuts in itertools.combinations(pool, n - 1):
            b = (0,) + cuts + (n_items,)
            s = part_sums(b)
            if max(s) > a.limit:
                continue
            score = (penalty * sum(c not in chap_cuts for c in cuts), max(s) - min(s))
            if best is None or score < best[0]:
                best = (score, b)
        if best:
            return best[1]
    return None


total = sum(cost)
n = max(1, -(-total // a.limit))
bounds = None
while bounds is None:
    bounds = best_split(n) if n > 1 else ((0, n_items) if total <= a.limit else None)
    n += 1 if bounds is None else 0
    if n > 10:
        raise SystemExit("拆不开：单个章节或段落超过上限")

os.makedirs(a.out, exist_ok=True)
for f in os.listdir(a.out):
    if re.fullmatch(r"longform_\d+\.docx", f):
        os.remove(os.path.join(a.out, f))
for i in range(len(bounds) - 1):
    d = docx.Document()
    for kind, v in items[bounds[i]:bounds[i + 1]]:
        if kind == "img":
            d.add_picture(io.BytesIO(v), width=Inches(6.2))
        elif kind == "head":
            d.add_heading(v, level=1)
        else:
            d.add_paragraph(v)
    path = os.path.join(a.out, f"longform_{i + 1}.docx")
    d.save(path)
    seg = items[bounds[i]:bounds[i + 1]]
    first_head = next((v for kind, v in seg if kind == "head"), "（无章节标题）")
    print(f"{path}: 图 {sum(kind == 'img' for kind, _ in seg)} 张，估算 {part_sums(bounds)[i]} 字，"
          f"{round(os.path.getsize(path) / 1e6, 1)} MB，首个章节「{first_head}」")
print(f"共 {len(bounds) - 1} 篇，全文估算 {total} 字（上限 {a.limit}）")
