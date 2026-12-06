"""List every picture in a pptx (slide, shape, media, position) and find its source file in the project.
For the Mac handoff: Keynote re-does the deck from the pptx and needs the original files back.

    python tools/images_manifest.py deck.pptx PROJECT_DIR OUT_CSV ["<frame_status map>"] [--last N]

  fig_map  frame_status's "图号:页号" line, e.g. "1:2 2:4 6:13,14" -> fills the fig column
  --last N only slides 1..N (leave out the template sample pages at the end)

Columns: slide, fig, shape, kind (picture / svg / fill), file (relative to PROJECT_DIR when inside it), how
(tag / corr 1.000 / svg), media (part in the pptx), media_px, source_w (pixels of the original; smaller media_px
= PowerPoint compressed it, put the original back), left / top / width / height in pt.

Sources: the KMCP_FILE tag that add_image / update_item write; otherwise thumbnail correlation against every
png/jpg under PROJECT_DIR (transparent PNGs composited on white, aspect ratio within 2 %, ties -> larger file).
SVG pictures point to svg/pNNN_*.svg from extract_svgs.py (run that first, into PROJECT_DIR/svg).
Pitfalls handled: SVG pictures have an a:blip with no r:embed (only asvg:svgBlip); pictures can sit inside
mc:AlternateContent and group shapes (group transforms applied).
"""
import csv, io, os, posixpath, re, sys, zipfile
import xml.etree.ElementTree as ET
import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
NS = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
      'asvg': 'http://schemas.microsoft.com/office/drawing/2016/SVG/main',
      'rel': 'http://schemas.openxmlformats.org/package/2006/relationships'}
R_ID = '{%s}id' % NS['r']
R_EMBED = '{%s}embed' % NS['r']
EMU = 12700.0
SKIP_DIRS = {'feishu_png', 'svg', '配音', '__pycache__', 'feishu', 'cover'}

argv = sys.argv[1:]
last = None
if '--last' in argv:
    i = argv.index('--last')
    last = int(argv[i + 1])
    del argv[i:i + 2]
if len(argv) < 3:
    raise SystemExit(__doc__)
deck, proj, out_csv = argv[0], os.path.abspath(argv[1]), argv[2]
fig_of = {}
if len(argv) > 3:
    for tok in argv[3].split():
        f, pages = tok.split(':')
        for p in pages.split(','):
            fig_of.setdefault(int(p), f)

z = zipfile.ZipFile(deck)


def rels(part):
    d, b = posixpath.split(part)
    rp = posixpath.join(d, '_rels', b + '.rels')
    out = {}
    if rp in z.namelist():
        for r in ET.fromstring(z.read(rp)).findall('rel:Relationship', NS):
            out[r.get('Id')] = posixpath.normpath(posixpath.join(d, r.get('Target')))
    return out


pres = ET.fromstring(z.read('ppt/presentation.xml'))
prels = rels('ppt/presentation.xml')
slides = [prels[s.get(R_ID)] for s in pres.find('p:sldIdLst', NS)]


def thumb(im):
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    g = np.asarray(im.convert('L').resize((48, 48), Image.BILINEAR), dtype=float).ravel()
    g -= g.mean()
    n = np.linalg.norm(g)
    return g / n if n else g


# --- candidate source images in the project
cands = []
for root, dirs, files in os.walk(proj):
    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
    for fn in files:
        if fn.lower().endswith(('.png', '.jpg', '.jpeg')):
            p = os.path.join(root, fn)
            try:
                with Image.open(p) as im:
                    w, h = im.size
                    im.draft('RGB', (256, 256))
                    t = thumb(im)
                cands.append((p, w, h, t))
            except Exception as e:
                print('skip', p, e)
print(len(cands), 'candidate images')


def xfrm_of(el):
    x = el.find('a:xfrm', NS)
    if x is None:
        return None
    off, ext = x.find('a:off', NS), x.find('a:ext', NS)
    return (float(off.get('x')), float(off.get('y')), float(ext.get('cx')), float(ext.get('cy')))


rows = []
mcache = {}
for si, part in enumerate(slides[:last] if last else slides, 1):
    srels = rels(part)
    root = ET.fromstring(z.read(part))
    tree = root.find('p:cSld/p:spTree', NS)

    def tag_of(nvpr):
        if nvpr is None:
            return ''
        t = nvpr.find('p:custDataLst/p:tags', NS)
        if t is None:
            return ''
        tx = ET.fromstring(z.read(srels[t.get(R_ID)]))
        for tg in tx.findall('p:tag', NS):
            if tg.get('name') == 'KMCP_FILE':
                return tg.get('val')
        return ''

    def walk(node, tf):
        for el in node:
            tagname = el.tag.split('}')[1]
            if tagname == 'AlternateContent':        # mc:AlternateContent -> take mc:Choice
                ch = el[0] if len(el) else None
                if ch is not None:
                    walk(list(ch), tf)
                continue
            if tagname == 'grpSp':
                gx = el.find('p:grpSpPr/a:xfrm', NS)
                off, ext = gx.find('a:off', NS), gx.find('a:ext', NS)
                coff, cext = gx.find('a:chOff', NS), gx.find('a:chExt', NS)
                ox, oy, cx, cy = (float(off.get('x')), float(off.get('y')), float(ext.get('cx')), float(ext.get('cy')))
                chx, chy, chw, chh = (float(coff.get('x')), float(coff.get('y')), float(cext.get('cx')), float(cext.get('cy')))
                sx, sy = (cx / chw if chw else 1), (cy / chh if chh else 1)

                def sub(x, y, w, h, tf=tf, ox=ox, oy=oy, chx=chx, chy=chy, sx=sx, sy=sy):
                    return tf(ox + (x - chx) * sx, oy + (y - chy) * sy, w * sx, h * sy)
                walk(list(el)[2:], sub)          # skip nvGrpSpPr, grpSpPr
            elif tagname in ('pic', 'sp'):
                if tagname == 'pic':
                    bf = el.find('p:blipFill', NS)
                    nv = el.find('p:nvPicPr', NS)
                    sppr = el.find('p:spPr', NS)
                else:
                    sppr = el.find('p:spPr', NS)
                    bf = sppr.find('a:blipFill', NS) if sppr is not None else None
                    nv = el.find('p:nvSpPr', NS)
                if bf is None:
                    continue
                blip = bf.find('a:blip', NS)
                if blip is None:
                    continue
                svg = blip.find('.//asvg:svgBlip', NS)
                if blip.get(R_EMBED) is None and svg is None:
                    continue
                name = nv.find('p:cNvPr', NS).get('name')
                tag = tag_of(nv.find('p:nvPr', NS))
                x = xfrm_of(sppr)
                if x is None:
                    continue
                L, T, W, H = tf(*x)
                media = srels[blip.get(R_EMBED) or svg.get(R_EMBED)]
                rows.append(dict(slide=si, fig=fig_of.get(si, ''), shape=name, kind='svg' if svg is not None else ('fill' if tagname == 'sp' else 'picture'),
                                 media=media, svg_media=srels[svg.get(R_EMBED)] if svg is not None else '', tag=tag,
                                 left=round(L / EMU, 1), top=round(T / EMU, 1), width=round(W / EMU, 1), height=round(H / EMU, 1)))

    walk(tree, lambda x, y, w, h: (x, y, w, h))

svgs = {}
svg_csv = os.path.join(proj, 'svg', '清单.csv')
if os.path.exists(svg_csv):
    for r in csv.DictReader(open(svg_csv, encoding='utf-8-sig')):
        svgs[(int(r['slide']), r['shape'])] = 'svg/' + r['file']

out = []
for r in rows:
    m = r['media']
    if m not in mcache:
        if m.endswith('.svg'):
            mcache[m] = ((0, 0), None)
        else:
            with Image.open(io.BytesIO(z.read(m))) as im:
                mcache[m] = (im.size, thumb(im))
    (mw, mh), mt = mcache[m]
    src, how, sw = '', '', ''
    if r['kind'] == 'svg':
        src, how = svgs.get((r['slide'], r['shape']), ''), 'svg'
    elif r['tag']:
        src, how = r['tag'], 'tag'
        if os.path.exists(src):
            with Image.open(src) as im:
                sw = im.size[0]
        else:
            how = 'tag (missing)'
    else:
        best = (-2, None)
        for p, w, h, t in cands:
            if abs(w / h - mw / mh) > 0.02 * (mw / mh):
                continue
            c = float(mt @ t)
            if c > best[0] + 1e-6 or (abs(c - best[0]) <= 1e-6 and best[1] and best[1][1] < w):
                best = (c, (p, w))
        if best[1]:
            src, sw, how = best[1][0], best[1][1], 'corr %.3f' % best[0]
        else:
            how = 'no match'
    if src and os.path.isabs(src):
        rel = os.path.relpath(src, proj)
        src = rel.replace('\\', '/') if not rel.startswith('..') else src
    out.append(dict(slide=r['slide'], fig=r['fig'], shape=r['shape'], kind=r['kind'], file=src, how=how,
                    media=r['media'].split('/')[-1], media_px=('%dx%d' % (mw, mh)) if mw else 'svg', source_w=sw,
                    left=r['left'], top=r['top'], width=r['width'], height=r['height']))

with open(out_csv, 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
    w.writeheader()
    w.writerows(out)
print(len(out), 'pictures ->', out_csv)
