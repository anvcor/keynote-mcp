"""Get an episode's materials ready before the writing starts (Windows + CODE V; PyMuPDF for patents).

The author's loop is 「制图然后写文段」: every frame needs a figure (structure, focus, material, datasheet,
MTF per focus distance, patent page, product card) and the numbers the paragraph quotes. Making each of those
on demand, mid-writing, is slow and invites made-up numbers. So at kickoff the agent runs this once:

    python tools/prep_assets.py init  <project>     # scan .len / patent PDFs / cutouts -> assets.json draft
    (check assets.json: names, which lenses, focus titles)
    python tools/prep_assets.py build <project>     # one CODE V session per lens, then layouts and patents

build writes, inside <project>/assets/:
    facts.json                  every number the script may quote, per lens and focus position, with its source
    layout/<id>_layout*.svg|png|dxf   structure drawings, all lenses at the same px/mm with the image plane aligned
    mtf/<id>_MTF_vs_Field_<pos>.png + _data.txt   CODE V MTF vs field for every focus position (author's VOD spectrum)
    patent/<PN>_p<k>.png        page 1 and the drawing pages of each patent PDF
and <project>/素材清单.md: per lens the facts, what is ready, the ready-to-run page commands
(layout_pages.py with the focus groups already worked out, datasheet_page.py, mtf_vs_field_page.py, product_card),
and what only the author can supply (cutouts, photos, price, official MTF).
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from keynote_mcp import lens_layout as LL  # noqa: E402

MACRO = r"E:\CODEV2026\macro\mtfvsfld.seq"
SPECTRUM = [("656.3", "10"), ("587.6", "27"), ("546.1", "29"), ("486.1", "23"), ("435.8", "11")]  # author's VOD
FREQS = [10, 30, 80]
NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[EeDd][-+]?\d+)?"
ED_VD = 75.0          # νd at or above: ED (H-FK61 / FCD1 / S-FPL51 are ~81)
HIGH_ND = 1.9
MOLD_PREFIX = ("D", "M", "K", "L")   # CDGM D-, HOYA M-, Sumita K-, OHARA L-: precision-moulding glasses


def fnum(s):
    s = s.strip()
    if s.upper().startswith("INF"):
        return float("inf")
    return float(s.replace("D", "E").replace("d", "e"))


# ------------------------------------------------------------------ LIS parsing --

def parse_lis(lis):
    """CODE V LIS text -> surfaces, spec, indices, zoom table, first-order table."""
    surf, cur = [], None
    lines = lis.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("SPECIFICATION DATA"):
            break
        m = re.match(r"^\s*>?\s*(\d+|STO|IMG|OBJ):\s+(\S+)\s+(\S+)(?:\s+(\S+))?", ln)
        if m:
            lab, r, t, g = m.groups()
            glass = g if g and not re.fullmatch(NUM, g) and g not in ("PIK", "OAL", "REFL", "TIR", "AIR") else None
            cur = dict(label=lab, r=fnum(r), t=fnum(t), glass=glass, asp=False)
            surf.append(cur)
        elif cur is not None and ln.strip().startswith("ASP:"):
            cur["asp"] = True
        i += 1
    out = {"surfaces": surf}
    m = re.search(r"^\s+(FNO|EPD|NAO)\s+(" + NUM + ")", lis, re.M)
    if m:
        out["aperture"] = (m.group(1), float(m.group(2)))
    m = re.search(r"^\s+WL\s+(.*)$", lis, re.M)
    out["wl"] = [float(x) for x in m.group(1).split()] if m else []
    for key in ("YRI", "YAN", "YIM", "YOB"):
        m = re.search(r"^\s+%s\s+((?:" % key + NUM + r"\s*)+(?:\n\s{10,}(?:" + NUM + r"\s*)+)*)", lis, re.M)
        if m:
            out["field_type"] = key
            out["fields"] = [float(x) for x in m.group(1).split()]
            break
    # refractive indices
    idx = {}
    m = re.search(r"REFRACTIVE INDICES\s*\n\s*GLASS CODE([^\n]*)\n((?:\s+\S+(?:\s+" + NUM + r")+\s*\n)+)", lis)
    if m:
        wls = [float(x) for x in m.group(1).split()]
        for row in m.group(2).splitlines():
            p = row.split()
            if len(p) > 1:
                idx[p[0]] = dict(zip(wls, [float(x) for x in p[1:]]))
    out["indices"] = idx
    # zoom data
    titles = dict((int(a), b) for a, b in re.findall(r'^\s+POS\s+(\d+)\s+"([^"]*)"', lis, re.M))
    out["pos_titles"] = titles
    zthi = {}
    zm = lis.find("ZOOM DATA")
    if zm >= 0:
        for lab, vals in re.findall(r"^\s+THI S(\d+|0)\s+((?:\S+\s*?)+)$", lis[zm:], re.M):
            zthi[int(lab)] = [fnum(v) for v in vals.split()]
    out["zoom_thi"] = zthi
    # first-order table (last one in the listing): rows NAME v1 v2 ...
    fo = {}
    k = lis.rfind("INFINITE CONJUGATES")
    if k >= 0:
        sect = None
        for row in lis[k:].splitlines():
            s = row.strip()
            if s.startswith("INFINITE CONJUGATES"):
                sect = "inf"
                continue
            if s.startswith("AT USED CONJUGATES"):
                sect = "used"
                continue
            if s in ("PARAXIAL IMAGE", "ENTRANCE PUPIL", "EXIT PUPIL"):
                sect = s.split()[0].lower()
                continue
            mm = re.match(r"^([A-Z][A-Z ]*?[A-Z])\s+((?:" + NUM + r"\s*)+)$", s)
            if mm and sect:
                fo["%s.%s" % (sect, mm.group(1))] = [fnum(v) for v in mm.group(2).split()]
            if s.startswith("Command End"):
                break
    out["first_order"] = fo
    return out


def display_glass(code):
    name, _, vendor = code.partition("_")
    v = vendor.upper()
    if v == "CDGM" and len(name) > 1 and name[0] in "HD" and name[1] != "-":
        name = name[0] + "-" + name[1:]
    elif v == "OHARA" and len(name) > 1 and name[0] in "SL" and name[1] != "-":
        name = name[0] + "-" + name[1:]
    return name, vendor


def lens_facts(P):
    """Elements, groups, glass data, aspherics, focus groups and per-position first-order data."""
    S = [s for s in P["surfaces"] if s["label"] != "OBJ"]
    # surface number including STO (LIS numbers STO as its position)
    for k, s in enumerate(S, 1):
        s["n"] = k
    elems = []
    k = 0
    while k < len(S) - 1:
        s = S[k]
        if s["glass"] and s["label"] != "IMG":
            elems.append(dict(front=k, back=k + 1, glass=s["glass"]))
        k += 1
    # cover glass: flat plate(s) at the end
    cover = []
    while elems and S[elems[-1]["front"]]["r"] == float("inf") and S[elems[-1]["back"]]["r"] == float("inf"):
        cover.insert(0, elems.pop())
    # groups (air-separated): element j and j+1 cemented when back of j == front of j+1
    groups = []
    for j, e in enumerate(elems):
        if groups and groups[-1][-1]["back"] == e["front"]:
            groups[-1].append(e)
        else:
            groups.append([e])
    wl = P["wl"]
    def nd_vd(code):
        n = P["indices"].get(code)
        if not n:
            return None, None
        def at(w):
            best = min(n, key=lambda x: abs(x - w))
            return n[best] if abs(best - w) < 1.0 else None
        nd, nF, nC, ng = at(587.6), at(486.1), at(656.3), at(435.8)
        vd = (nd - 1) / (nF - nC) if nd and nF and nC else None
        # anomalous partial dispersion: ΔPgF against the normal line PgF = 0.6438 − 0.001682 νd
        dpgf = ((ng - nF) / (nF - nC) - (0.6438 - 0.001682 * vd)) if vd and ng else None
        return nd, vd, dpgf
    el_out = []
    for j, e in enumerate(elems, 1):
        nd, vd, dpgf = nd_vd(e["glass"])
        name, vendor = display_glass(e["glass"])
        asp = [S[k]["n"] for k in (e["front"], e["back"]) if S[k]["asp"]]
        el_out.append(dict(element=j, surfaces=[S[e["front"]]["n"], S[e["back"]]["n"]], glass=name, vendor=vendor,
                           nd=round(nd, 5) if nd else None, vd=round(vd, 2) if vd else None,
                           dPgF=round(dpgf, 4) if dpgf is not None else None,
                           ed=bool(vd and vd >= ED_VD),
                           # FCD515 / S-FPM2-class glasses: νd 60–75 with clearly positive ΔPgF, often sold as "ED"
                           ed_like=bool(vd and 60 <= vd < ED_VD and dpgf is not None and dpgf >= 0.01),
                           high_index=bool(nd and nd >= HIGH_ND),
                           aspheric_surfaces=asp, moulding_glass_guess=bool(asp and name[:1] in MOLD_PREFIX and "-" in name[:2])))
    # z of every surface per zoom position
    zthi = P["zoom_thi"]
    npos = max([len(v) for v in zthi.values()] or [1])
    def thi(k, pos):
        n = S[k]["n"]
        if n in zthi and pos < len(zthi[n]):
            return zthi[n][pos]
        return S[k]["t"]
    z = []
    for pos in range(npos):
        zz, acc = [], 0.0
        for k in range(len(S)):
            zz.append(acc)
            t = thi(k, pos)
            acc += 0.0 if t == float("inf") else t
        z.append(zz)
    # motion groups: split the element list at gaps whose thickness changes with zoom position
    moving_gap = {S[k]["n"] for k in range(len(S)) if S[k]["n"] in zthi and k > 0 and len(set(round(v, 4) for v in zthi[S[k]["n"]])) > 1}
    segs, cur = [], [1]
    for j in range(1, len(elems)):
        # the air space may pass through the stop or dummy surfaces: any changing THI in between splits
        between = {S[k]["n"] for k in range(elems[j - 1]["back"], elems[j]["front"])}
        if between & moving_gap:
            segs.append(cur)
            cur = [j + 1]
        else:
            cur.append(j + 1)
    segs.append(cur)
    fgroups = []
    for gi, seg in enumerate(segs, 1):
        f = elems[seg[0] - 1]["front"]
        travel = [round(z[p][f] - z[0][f], 3) for p in range(npos)]
        moving = any(abs(t) > 1e-3 for t in travel)
        d = travel[-1]
        fgroups.append(dict(group=gi, elements=[seg[0], seg[-1]], moving=moving, travel_mm=travel,
                            direction=None if not moving else ("image" if d > 0 else "object")))
    fo = P["first_order"]
    def row(key):
        return fo.get(key) or [None] * npos
    titles = P["pos_titles"]
    track0 = z[0][len(S) - 1] - z[0][0]
    positions = []
    for p in range(npos):
        g = lambda key: (row(key)[p] if p < len(row(key)) else None)
        od = g("used.OBJ DIS")
        od = None if od is None or od > 1e8 else od  # CODE V writes infinity as 1e10..1e15
        positions.append(dict(pos=p + 1, title=titles.get(p + 1, "INF" if p == 0 else "Z%d" % (p + 1)),
                              object_distance_mm=od,
                              # focus distances on spec sheets are measured from the image plane (sensor)
                              object_to_image_mm=None if od is None else round(od + track0, 1),
                              magnification=g("used.RED"), efl=g("inf.EFL"), working_fno=g("used.FNO"),
                              half_field_deg=g("paraxial.ANG"), image_height=g("paraxial.HT"),
                              entrance_pupil_dia=g("entrance.DIA"), oal_s1_to_last=g("used.OAL"), bfl=g("inf.BFL")))
    track = z[0][len(S) - 1] - z[0][0]
    asp_el = [e["element"] for e in el_out if e["aspheric_surfaces"]]
    return dict(
        elements=len(elems), groups=len(groups),
        cemented=[[elems.index(g[0]) + 1, elems.index(g[-1]) + 1] for g in groups if len(g) > 1],
        cover_glass=[dict(glass=display_glass(c["glass"])[0], thickness=S[c["front"]]["t"]) for c in cover],
        aperture=P.get("aperture"), field_type=P.get("field_type"), max_field=max(P.get("fields") or [0]),
        wavelengths=wl, total_track_s1_to_image=round(track, 3),
        stop_surface=next((s["n"] for s in S if s["label"] == "STO"), None),
        aspheric_elements=asp_el, ed_elements=[e["element"] for e in el_out if e["ed"]],
        high_index_elements=[e["element"] for e in el_out if e["high_index"]],
        element_table=el_out, focus_groups=fgroups, positions=positions)


# ------------------------------------------------------------------ MTF table --

def parse_mtf_table(text):
    """mtfvsfld output -> {freq: [(field, S, T), ...]}"""
    out, f = {}, None
    for ln in text.splitlines():
        m = re.search(r"Frequency\s*=>\s*(" + NUM + ")", ln)
        if m:
            f = float(m.group(1))
            out[f] = []
            continue
        m = re.match(r"^\s+(" + NUM + r")\s+(" + NUM + r")\s+(" + NUM + r")\s*$", ln)
        if m and f is not None:
            out[f].append(tuple(float(x) for x in m.groups()))
    return out


def mtf_summary(tab, hmax):
    """30/10/80 lp/mm at 0, 0.5, 0.7, 1.0 field (nearest rows)."""
    res = {}
    for f, rows in tab.items():
        if not rows:
            continue
        pick = {}
        for frac in (0.0, 0.5, 0.7, 1.0):
            r = min(rows, key=lambda x: abs(x[0] - frac * hmax))
            pick["%.1f" % frac] = dict(field_mm=r[0], S=r[1], T=r[2])
        res["%g" % f] = pick
    return res


# ------------------------------------------------------------------ steps --

def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()


def short_id(name, taken):
    """'MEIKE AF 58mm F1.2 MIX' -> 'meike58f12' (brand + focal + aperture), unique within the project."""
    brand = re.sub(r"[^A-Za-z0-9]", "", name.split()[0]).lower()
    m = re.search(r"(\d+(?:-\d+)?)\s*mm", name, re.I)
    a = re.search(r"\bF\s?(\d+(?:\.\d+)?)", name)
    sid = brand + (m.group(1).replace("-", "_") if m else "") + ("f" + a.group(1).replace(".", "") if a else "")
    if not m:
        sid = slug(name)
    base, k = sid, 2
    while sid in taken:
        sid, k = "%s_%d" % (base, k), k + 1
    taken.add(sid)
    return sid


def cmd_init(proj):
    lens = sorted(p for p in glob.glob(os.path.join(proj, "**", "*.len"), recursive=True)
                  if not re.search(r"(_TR|_tol|_TOL|backup|_bak)", os.path.basename(p)) and os.sep + "assets" + os.sep not in p)
    pdfs = sorted(glob.glob(os.path.join(proj, "**", "*.pdf"), recursive=True) + glob.glob(os.path.join(proj, "**", "*.PDF"), recursive=True))
    out = {"project": os.path.basename(os.path.abspath(proj)), "lenses": [], "mtf_freqs": FREQS,
           "spectrum": ["%s:%s" % s for s in SPECTRUM], "px_per_mm": 14.3,
           "notes": "role: main = 本期主角, compare = 对比镜头（只出结构图和数据卡）. 改完再跑 build。"}
    taken = set()
    for p in lens:
        stem = os.path.splitext(os.path.basename(p))[0]
        name = stem.replace("_", " ")
        brand, _, model = name.partition(" ")
        pn = None
        for q in pdfs:
            m = re.search(r"(CN|JP|US|WO)\s?\d{6,}[A-Z]?\d?", os.path.basename(q))
            if m and os.path.dirname(q).startswith(os.path.dirname(p)):
                pn = os.path.relpath(q, proj)
        L = {"id": short_id(name, taken), "name": name, "brand": brand, "model": model,
             "len": os.path.relpath(p, proj), "role": "main", "patent_pdf": pn}
        L["product_photos"] = find_product_photos(proj, L)
        out["lenses"].append(L)
    path = os.path.join(proj, "assets.json")
    if os.path.exists(path):
        raise SystemExit("已有 %s，不覆盖。要重建先删掉它。" % path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    print("\n写好 %s：核对镜头名 / role / 专利 PDF 后跑 build。" % path)


def run_lens(lens_path, out_mtf, lid, freqs, spectrum, log):
    eng = LL.CodeV()
    res = {}
    try:
        shutil.copyfile(lens_path, os.path.join(eng.dir, "s.len"))
        eng.cmd("RES s")
        lis = eng.cmd("LIS", check=False)
        P = parse_lis(lis)
        facts = lens_facts(P)
        res["facts"] = facts
        eng.cmd("WL " + " ".join(w for w, _ in spectrum))
        eng.cmd("WTW " + " ".join(wt for _, wt in spectrum))
        eng.cmd("REF 3")
        mtf = []
        from mtf_vs_field_page import trim_border
        for p in facts["positions"]:
            tag = re.sub(r"[^A-Za-z0-9.]+", "_", p["title"]).strip("_") or "Z%d" % p["pos"]
            png = os.path.join(out_mtf, "%s_MTF_vs_Field_%s.png" % (lid, tag))
            tab = os.path.join(out_mtf, "%s_MTF_vs_Field_%s_data.txt" % (lid, tag))
            eng.cmd('TIT "%s"' % p["title"].replace('"', ""), check=False)
            name = "mtf%d" % p["pos"]
            eng.cmd("WGF PNG %s 1600 953" % name)
            eng.cmd("DCS NO", check=False)
            out = eng.cmd('in "%s" %s %d 11' % (MACRO, " ".join(str(f) for f in freqs), p["pos"]), check=False)
            src = os.path.join(eng.dir, name + ".png")
            if not os.path.isfile(src) or "MTF Results" not in out:
                log("  MTF 位置 %d 没出图：%s" % (p["pos"], out[-300:].strip()))
                continue
            shutil.copyfile(src, png)
            trim_border(png)
            with open(tab, "w", encoding="utf-8") as f:
                f.write("光谱 %s（参考波长第 3 个）\n" % " ".join("%s:%s" % s for s in spectrum) + out[out.index("MTF Results") - 20:])
            hmax = facts["max_field"] if facts["field_type"] == "YRI" else (p["image_height"] or facts["max_field"])
            mtf.append(dict(pos=p["pos"], title=p["title"], png=png, data=tab,
                            summary=mtf_summary(parse_mtf_table(out), hmax)))
        res["mtf"] = mtf
    finally:
        eng.close()
    return res


def render_patent(pdf, out_dir, pn, log):
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    os.makedirs(out_dir, exist_ok=True)
    doc = fitz.open(pdf)
    files = []
    for i, page in enumerate(doc):
        area = page.rect.width * page.rect.height
        img_area = 0.0
        for info in page.get_image_info():
            b = info.get("bbox")
            if b:
                img_area += max(0, b[2] - b[0]) * max(0, b[3] - b[1])
        text = page.get_text().strip()
        drawing = img_area / area > 0.25 and len(text) < 600
        if i == 0 or drawing:
            p = os.path.join(out_dir, "%s_p%d.png" % (pn, i + 1))
            page.get_pixmap(dpi=200).save(p)
            files.append(dict(page=i + 1, png=p, kind="首页" if i == 0 else "附图页"))
    log("  专利 %s：%d 页里渲染了 %d 页" % (pn, len(doc), len(files)))
    return files


def _photo_matcher(L):
    """File names of source photos are often glued ('meike35f12mix_leak_1'): strip separators and look for
    brand, focal length and aperture digits in that order ('MEIKE AF 35mm F1.2 MIX' -> meike…35…12)."""
    brand = re.sub(r"[^a-z0-9]", "", (L.get("brand") or "").lower())
    m = re.search(r"(\d+)\s*mm", L["name"], re.I)
    focal = m.group(1) if m else ""
    m = re.search(r"\bF\s?(\d+(?:\.\d+)?)", L["name"])
    ap = m.group(1).replace(".", "") if m else ""
    rx = re.compile(re.escape(brand) + r".*?" + focal + r"(?:mm)?(?!\d)" + (r".*?f?" + ap + r"(?!\d)" if ap else ""))
    return lambda f: bool(rx.search(re.sub(r"[^a-z0-9]", "", os.path.splitext(os.path.basename(f))[0].lower())))


def find_product_photos(proj, L):
    """Source photos for an automatic cut-out: 白底图/src*/ (or product_src/), matched by the lens name."""
    pats = [os.path.join(proj, "*", "src*", "*"), os.path.join(proj, "product_src", "*")]
    ok = _photo_matcher(L)
    files = sorted({f for p in pats for f in glob.glob(p) if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))})
    return [os.path.relpath(f, proj) for f in files if ok(f) and "_preview" not in os.path.basename(f)]


def make_cutouts(proj, L, log):
    """PhotoCraft cut-outs of the lens's product photos into 白底图/ (<Name>_<k>_photocraft.png)."""
    import cutout as CO
    outdir = os.path.join(proj, "白底图")
    os.makedirs(outdir, exist_ok=True)
    made = []
    for k, item in enumerate(L.get("product_photos") or [], 1):
        # an entry is a path, or {"path": ..., "rect": [x, y, w, h]} for a busy background (Object Selection)
        rel, rect = (item, None) if isinstance(item, str) else (item["path"], item.get("rect"))
        src = os.path.join(proj, rel)
        out = os.path.join(outdir, "%s_%d_photocraft.png" % (L["name"].replace(" ", "_"), k))
        if os.path.exists(out) and os.path.getmtime(out) >= max(os.path.getmtime(src), os.path.getmtime(os.path.join(proj, "assets.json"))):
            made.append(dict(out=out, src=rel, reused=True))
            continue
        try:
            r = CO.cutout(src, out, mode=L.get("cutout_mode", "auto"), rect=rect)
            r["src"] = rel
            made.append(r)
            log("  抠图（PhotoCraft，%s）：%s" % (r["mode"], os.path.relpath(out, proj)))
        except Exception as e:
            log("  抠图失败 %s：%s" % (rel, e))
    return made


def find_cutouts(proj, L):
    dirs = [d for d in glob.glob(os.path.join(proj, "*")) if os.path.isdir(d) and re.search(r"白底|whitebg|cutout", os.path.basename(d), re.I)]
    brand = (L.get("brand") or "").lower()
    m = re.search(r"(\d+)\s*mm", L["name"], re.I)
    focal = m.group(1) if m else None
    m = re.search(r"\bF\s?(\d+(?:\.\d+)?)", L["name"])  # \b: not the F of "AF"
    ap = m.group(1) if m else None
    ap_tokens = set()
    if ap:
        a2 = ap.replace(".", "")
        ap_tokens = {"f" + ap, "f" + a2, ap} | ({a2} if a2 != focal else set())
    hits = []
    for d in dirs:
        for f in glob.glob(os.path.join(d, "*.png")):
            b = os.path.splitext(os.path.basename(f))[0].lower()
            tok = set(re.split(r"[_\-\s]+", b))
            if brand and brand not in tok:
                continue
            if focal and not ({focal, focal + "mm"} & tok):
                continue
            if ap_tokens and not (ap_tokens & tok):
                continue
            hits.append(os.path.relpath(f, proj))
    # the author's own cutouts first, then PhotoCraft ones, downloaded "official" pictures last
    return sorted(hits, key=lambda p: ("official" in p.lower(), "photocraft" in p.lower(), p))


def fmt(v, nd=2):
    return "—" if v is None else ("%.*f" % (nd, v))


def write_manifest(proj, cfg, data, path):
    L = []
    w = L.append
    w("# 素材清单：%s" % cfg.get("project", ""))
    w("")
    w("由 `tools/prep_assets.py build` 生成（%s）。写稿时数字从这里和 `assets/facts.json` 取，图从 `assets/` 取；" % time.strftime("%Y-%m-%d %H:%M"))
    w("这里的数字都来自还原模型（CODE V），正文里按「还原推定」写。厂商规格、价格、发布日期不在这里，写稿前和作者确认。")
    w("")
    for lid, d in data.items():
        Lc = d["cfg"]
        F = d.get("facts")
        w("## %s（`%s`，%s）" % (Lc["name"], lid, "主角" if Lc.get("role") == "main" else "对比"))
        w("")
        if not F:
            w("CODE V 没跑出来：%s" % d.get("error", ""))
            w("")
            continue
        p1 = F["positions"][0]
        ap = F["aperture"]
        w("| 项 | 数值 |")
        w("|---|---|")
        w("| 片 / 组 | %d 片 %d 组（胶合：%s） |" % (F["elements"], F["groups"], "、".join("L%d–L%d" % tuple(c) for c in F["cemented"]) or "无"))
        w("| 焦距（INF） | %s mm |" % fmt(p1["efl"]))
        w("| 光圈 | %s %s（INF 工作 F 数 %s） |" % (ap[0] if ap else "", fmt(ap[1] if ap else None, 3), fmt(p1["working_fno"], 3)))
        w("| 像高 / 半视角 | %s mm / %s° |" % (fmt(p1["image_height"]), fmt(p1["half_field_deg"])))
        w("| 总长（S1→像面） | %s mm（光阑在第 %s 面） |" % (fmt(F["total_track_s1_to_image"]), F["stop_surface"]))
        cg = F["cover_glass"]
        w("| 保护玻璃 | %s |" % ("、".join("%s %.2f mm" % (c["glass"], c["thickness"]) for c in cg) or "无"))
        w("| 非球面 | %s |" % ("、".join("L%d（面 %s）" % (e["element"], "/".join(map(str, e["aspheric_surfaces"]))) for e in F["element_table"] if e["aspheric_surfaces"]) or "无"))
        w("| ED（νd≥%d） | %s |" % (ED_VD, "、".join("L%d %s νd %.1f" % (e["element"], e["glass"], e["vd"]) for e in F["element_table"] if e["ed"]) or "无"))
        like = [e for e in F["element_table"] if e.get("ed_like")]
        if like:
            w("| 疑似 ED（νd 60–75、ΔPgF≥0.01） | %s（厂商常标作 ED，以官方说法为准） |"
              % "、".join("L%d %s νd %.1f ΔPgF %+.3f" % (e["element"], e["glass"], e["vd"], e["dPgF"]) for e in like))
        mv = [g for g in F["focus_groups"] if g["moving"]]
        lr = lambda a, b: "L%d" % a if a == b else "L%d–L%d" % (a, b)
        w("| 对焦 | %s |" % ("；".join("G%d（%s）向%s方移动 %.2f mm" % (g["group"], lr(*g["elements"]), "像" if g["direction"] == "image" else "物", abs(g["travel_mm"][-1])) for g in mv) or "无移动组"))
        w("")
        if len(F["positions"]) > 1:
            w("| 位置 | 物距（物→S1 / 物→像面） | 倍率 | 焦距 | 工作 F 数 | 半视角 |")
            w("|---|---|---|---|---|---|")
            for p in F["positions"]:
                dist = "∞" if p["object_distance_mm"] is None else "%.0f / %.0f mm" % (p["object_distance_mm"], p["object_to_image_mm"])
                w("| %d %s | %s | %s | %s | %s | %s° |" % (p["pos"], p["title"], dist,
                                                       fmt(p["magnification"], 3), fmt(p["efl"]), fmt(p["working_fno"], 3), fmt(p["half_field_deg"])))
            w("")
            w("厂商标的最近对焦距离按「物→像面」算。")
            w("")
        w("玻璃（νd）：" + "，".join("L%d %s %s%s" % (e["element"], e["glass"], "%.1f" % e["vd"] if e["vd"] else "", "（ED）" if e["ed"] else "")
                                  for e in F["element_table"]))
        w("")
        if d.get("mtf"):
            w("MTF（衍射，VOD 光谱；S / T，视场 0 / 0.5 / 0.7 / 1.0）：")
            w("")
            w("| 位置 | lp/mm | 0 | 0.5 | 0.7 | 1.0 |")
            w("|---|---|---|---|---|---|")
            for m in d["mtf"]:
                for f, s in m["summary"].items():
                    w("| %s | %s | %s |" % (m["title"], f, " | ".join("%.2f / %.2f" % (s[k]["S"], s[k]["T"]) for k in ("0.0", "0.5", "0.7", "1.0"))))
            w("")
        # assets + ready pages
        w("素材：")
        w("")
        lay = d.get("layout") or {}
        w("- 结构图：%s" % ("、".join("`%s`" % os.path.relpath(f, proj) for f in lay.get("files", []) if f.endswith((".svg", ".png"))) or "✗"))
        w("- MTF：%s" % ("、".join("`%s`" % os.path.relpath(m["png"], proj) for m in d.get("mtf", []))
                         or ("—（对比镜头不出；要的话把 role 改成 main）" if Lc.get("role") != "main" else "✗")))
        pt = d.get("patent") or []
        w("- 专利页：%s" % ("、".join("`%s`（%s）" % (os.path.relpath(x["png"], proj), x["kind"]) for x in pt) or ("✗ 没有 PDF" if not Lc.get("patent_pdf") else "✗")))
        cut = d.get("cutouts") or []
        own = [c for c in cut if not re.search(r"official|_bh|amazon|jd|photocraft", c, re.I)]
        auto = [c for c in cut if "photocraft" in c.lower()]
        def tag(c):
            if c in own:
                return ""
            if c in auto:
                return "（PhotoCraft 自动抠图，预览 `%s_preview.jpg`，先看边缘）" % os.path.splitext(os.path.basename(c))[0]
            return "（下载图，只当占位）"
        if own or auto:
            tail = "" if own else "；作者给了自己的抠图就替换"
        elif Lc.get("product_photos"):
            tail = " 原图有了但没抠成，看 build 的日志"
        else:
            tail = " **缺产品原图**：找官网 / 店铺 / 新闻图放进 `白底图/src_<id>/`，再 build（会用 PhotoCraft 自动抠）"
        w("- 产品抠图：%s%s" % ("、".join("`%s`%s" % (c, tag(c)) for c in cut) if cut else "✗", tail))
        w("")
        if Lc.get("role") == "main":
            lens_rel = Lc["len"]
            svg = next((f for f in lay.get("files", []) if f.endswith("_layout.svg")), None)
            ppt_svg = next((f for f in lay.get("files", []) if f.endswith("_layout_ppt.svg")), None)
            groups = " ".join("%d-%d" % tuple(g["elements"]) for g in F["focus_groups"])
            focus = " ".join("%d:%s" % (g["group"], "right" if g["direction"] == "image" else "left") for g in mv)
            w("可以直接做的页（`--after` 换成要插的位置，先 `get_deck` 看现场）：")
            w("")
            w("```")
            if svg and mv:
                w('python tools/layout_pages.py "%s" DECK.pptx --after N --name "%s" --svg "%s" --template-slide T --groups %s --focus %s --prefix %s'
                  % (lens_rel, Lc["name"], os.path.relpath(svg, proj), groups, focus, lid))
            if ppt_svg:
                w('python tools/datasheet_page.py "%s" DECK.pptx --after N --title "%s" --svg "%s" --prefix %s' % (lens_rel, Lc["name"], os.path.relpath(ppt_svg, proj), lid))
            for m in d.get("mtf", []):
                w('python tools/mtf_vs_field_page.py "%s" DECK.pptx --after N --png-dir assets/mtf --name %s --brand "%s" --model "%s" --zoom %d --tag %s'
                  % (lens_rel, lid, Lc.get("brand", ""), Lc.get("model", ""), m["pos"], re.sub(r"[^A-Za-z0-9.]+", "_", m["title"]).strip("_")))
            w("```")
            w("")
            if cut:
                w("产品页（keynote 工具）：`product_card` products=[{image: \"%s\", name: \"%s\", badge: \"【待补：Since 日期或价格】\"}]"
                  % (cut[0].replace("\\", "/"), Lc["name"]))
                w("")
            if len(F["focus_groups"]) > 1:
                w("分群按对焦时动不动切（`--groups`）；作者或专利另有分群（G1–G4 之类）时以那个为准。")
                w("")
    w("## 待补（只有作者 / 网上能给）")
    w("")
    w("- 每支的发布日期或价格（产品页标签；价格来源先问作者：官方价还是京东）")
    w("- 官方 MTF 图、官方规格（片组、最近对焦、滤镜、重量）")
    w("- 实拍样张、外观照片、实测 MTF（MTF Mapper）")
    miss = [d["cfg"]["name"] for d in data.values() if not d.get("cutouts")]
    if miss:
        w("- 产品原图（有了就能用 PhotoCraft 自动抠）：" + "、".join(miss))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def cmd_build(proj, only=None, skip_mtf=False):
    with open(os.path.join(proj, "assets.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    A = os.path.join(proj, "assets")
    for sub in ("layout", "mtf", "patent"):
        os.makedirs(os.path.join(A, sub), exist_ok=True)
    t0 = time.time()
    log = lambda s: print(s, flush=True)
    spectrum = [tuple(x.split(":")) for x in cfg.get("spectrum") or ["%s:%s" % s for s in SPECTRUM]]
    freqs = cfg.get("mtf_freqs") or FREQS
    data = {}
    old = {}
    fj = os.path.join(A, "facts.json")
    if os.path.isfile(fj):
        with open(fj, encoding="utf-8") as f:
            old = json.load(f).get("lenses", {})
    for Lc in cfg["lenses"]:
        lid = Lc["id"]
        if only and lid not in only:
            if lid in old:
                data[lid] = dict(old[lid], cfg=Lc)
            continue
        d = {"cfg": Lc}
        lp = os.path.join(proj, Lc["len"])
        with_mtf = not skip_mtf and Lc.get("role") == "main"
        log("%s：CODE V（数据卡%s）" % (Lc["name"], " + 各对焦位置 MTF" if with_mtf else ""))
        try:
            if with_mtf:
                d.update(run_lens(lp, os.path.join(A, "mtf"), lid, freqs, spectrum, log))
            else:
                d.update(run_lens_facts_only(lp))
                kept = [m for m in (old.get(lid) or {}).get("mtf", []) if os.path.isfile(m.get("png", ""))]
                if kept:  # --no-mtf keeps the charts made by an earlier build
                    d["mtf"] = kept
        except Exception as e:
            d["error"] = str(e)
            log("  失败：%s" % e)
        if Lc.get("patent_pdf"):
            pdf = os.path.join(proj, Lc["patent_pdf"])
            pn = re.sub(r"\W+", "", os.path.splitext(os.path.basename(pdf))[0])
            try:
                d["patent"] = render_patent(pdf, os.path.join(A, "patent"), pn, log)
            except Exception as e:
                log("  专利渲染失败：%s" % e)
        # product cut-outs: use what is there; otherwise cut the source photos out with PhotoCraft
        if "product_photos" not in Lc:
            Lc["product_photos"] = find_product_photos(proj, Lc)
        have = [c for c in find_cutouts(proj, Lc) if not re.search(r"official|_bh|amazon|jd|photocraft", c, re.I)]
        if not have and Lc.get("product_photos"):
            d["cutout_runs"] = make_cutouts(proj, Lc, log)
        d["cutouts"] = find_cutouts(proj, Lc)
        data[lid] = d
    # layouts: all lenses in one CODE V session, same px/mm, image plane aligned
    todo = [L for L in cfg["lenses"] if not only or L["id"] in only]
    if todo:
        log("结构图：%d 支，%.1f px/mm" % (len(todo), cfg.get("px_per_mm", 14.3)))
        try:
            r = LL.export_layouts([os.path.join(proj, L["len"]) for L in todo], os.path.join(A, "layout"),
                                  px_per_mm=cfg.get("px_per_mm", 14.3), formats=("svg", "dxf", "png"), names=[L["id"] for L in todo],
                                  rim=[L.get("rim", "both") for L in todo])      # per lens in assets.json; default both + compare PNG, the author picks
            for L, x in zip(todo, r["lenses"]):
                data[L["id"]]["layout"] = dict(files=x["files"], elements=x["elements"])
        except Exception as e:
            log("  结构图失败：%s" % e)
    with open(fj, "w", encoding="utf-8") as f:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M"), "note": "还原模型数据（CODE V）；MTF 为衍射 MTF、作者 VOD 光谱",
                   "lenses": {k: {kk: vv for kk, vv in v.items() if kk != "cfg"} for k, v in data.items()}}, f, ensure_ascii=False, indent=1)
    write_manifest(proj, cfg, data, os.path.join(proj, "素材清单.md"))
    log("完成，用时 %.0f 秒：assets/facts.json、素材清单.md" % (time.time() - t0))


def run_lens_facts_only(lens_path):
    eng = LL.CodeV()
    try:
        shutil.copyfile(lens_path, os.path.join(eng.dir, "s.len"))
        eng.cmd("RES s")
        return {"facts": lens_facts(parse_lis(eng.cmd("LIS", check=False)))}
    finally:
        eng.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("init")
    a.add_argument("project")
    b = sub.add_parser("build")
    b.add_argument("project")
    b.add_argument("--only", nargs="*", help="只重做这些 id")
    b.add_argument("--no-mtf", action="store_true", help="跳过 MTF（只要数据卡和结构图）")
    x = ap.parse_args()
    if x.cmd == "init":
        cmd_init(x.project)
    else:
        cmd_build(x.project, x.only, x.no_mtf)


if __name__ == "__main__":
    main()
