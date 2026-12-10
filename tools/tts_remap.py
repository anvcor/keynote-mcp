# -*- coding: utf-8 -*-
"""文稿改动后重切块：已经合成过的小块按“文字完全相同”从旧块号搬到新块号，列出还要合成的块（只花改动那部分的钱）。

来历：《光学设计方法史》配音（2026-12-09）`配音\\remap_takes.py`。那一期文稿两次改动后重切块：第一次 316 → 318 块、搬过来 201 块；
第二次（去防御性写作 + 新开场）307 块里只有 62 块、6,851 字要重合成。原脚本写死了 chunks_v2.json / takes / takes_v3，这里改成参数。

做法：
  1. 改稿前先把旧的 chunks.json 和 takes\\ 留一份（改名 chunks_v2.json、takes_v2\\），再用 tts_chunks.py 按新文稿重切出新的 chunks.json。
  2. 本脚本：旧块里每段文字取最新的那个音频（c021b 比 c021 新，和 tts_join.py 一样按 cNNN[a-z]? 精确匹配，c10 不会匹配到 c100），
     新块文字和某个旧块完全相同就复制过去改成新块号；新目录里已经有的不动。
  3. 输出 run_now.json = 还没有音频的新块 [[块号, 文字], …]，直接喂给 tts_batch.js 的 __ttsRun。合成完 tts_join.py 重拼。
读法替换（合成稿）要在切块之前做完，不然同一句因为读法不同会被当成改过。

用法：
  python -X utf8 tools/tts_remap.py <旧 chunks.json> <旧 takes 目录> <新 chunks.json> <新 takes 目录> [--runlist run_now.json]
"""
import argparse
import glob
import json
import os
import re
import shutil
from pathlib import Path


def best(folder, cid):
    fs = sorted(f for f in glob.glob(str(Path(folder) / (cid + "*.mp3")))
                if re.fullmatch(re.escape(cid) + "[a-z]?[.]mp3", os.path.basename(f)))
    return fs[-1] if fs else None


def main(argv=None):
    ap = argparse.ArgumentParser(description="move synthesized TTS chunks to new chunk ids by identical text")
    ap.add_argument("old_chunks")
    ap.add_argument("old_takes")
    ap.add_argument("new_chunks")
    ap.add_argument("new_takes")
    ap.add_argument("--runlist", help="still-to-synthesize list (default: run_now.json next to the new chunks.json)")
    a = ap.parse_args(argv)
    old = json.loads(Path(a.old_chunks).read_text(encoding="utf-8"))
    new = json.loads(Path(a.new_chunks).read_text(encoding="utf-8"))
    src, dst = Path(a.old_takes), Path(a.new_takes)
    if src.resolve() == dst.resolve():
        raise SystemExit("old and new takes folders must differ (copy, never move)")
    dst.mkdir(parents=True, exist_ok=True)
    by_text = {}
    for c in old:
        f = best(src, c["id"])
        if f:
            by_text.setdefault(c["text"], f)
    copied, todo = 0, []
    for c in new:
        if best(dst, c["id"]):
            continue
        f = by_text.get(c["text"])
        if f:
            shutil.copy2(f, dst / (c["id"] + ".mp3"))
            copied += 1
        else:
            todo.append([c["id"], c["text"]])
    runlist = Path(a.runlist) if a.runlist else Path(a.new_chunks).with_name("run_now.json")
    runlist.write_text(json.dumps(todo, ensure_ascii=False), encoding="utf-8")
    print(f"old takes with text: {len(by_text)} | copied: {copied} | still to synthesize: {len(todo)} "
          f"({sum(len(t) for _, t in todo)} chars) -> {runlist}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
