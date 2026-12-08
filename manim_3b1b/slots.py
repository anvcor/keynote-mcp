"""机器级渲染名额：同一台机器上所有会话、所有 fastrender 渲染进程共用 N 个名额。

几个会话（或 subagent）同时出片时，每个进程都占一个核画图、再加编码和 numba 线程，4K 下每个 0.6–1 GB 内存；
进程数超过物理核数以后谁都不会更快，还会互相拖慢、把内存吃满（2026-12-08 实测：12 个进程不比 8 个快）。
所以每个渲染进程开工前先拿一个名额，拿不到就排队；进程结束（包括崩溃）时操作系统自动释放文件锁。

名额 = 目录 FAST_SLOT_DIR（默认 E:\\claude_cache\\manim_slots，没有 E 盘时用系统临时目录）里的 slot<k>.lock，
数量 FAST_SLOTS（默认 物理核数 = 逻辑核数 / 2）；FAST_SLOTS=0 关闭。slot<k>.who 写着是谁拿着（进程号、命令）。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

_held = None


def slot_dir() -> str:
    d = os.environ.get("FAST_SLOT_DIR")
    if d:
        return d
    if os.path.isdir("E:\\claude_cache"):
        return "E:\\claude_cache\\manim_slots"
    return os.path.join(tempfile.gettempdir(), "manim_slots")


def n_slots() -> int:
    v = os.environ.get("FAST_SLOTS")
    if v is not None:
        return int(v)
    return max(2, (os.cpu_count() or 8) // 2)


def _try_lock(f) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def acquire(label: str = "") -> int | None:
    """拿一个名额，拿不到就等。返回名额编号；名额关闭时返回 None。同一进程重复调用无害。"""
    global _held
    n = n_slots()
    if n <= 0:
        return None
    if _held is not None:
        return _held[1]
    d = slot_dir()
    os.makedirs(d, exist_ok=True)
    t0, told = time.time(), False
    while True:
        for k in range(n):
            f = open(os.path.join(d, f"slot{k}.lock"), "a+b")
            if _try_lock(f):
                _held = (f, k)
                try:
                    with open(os.path.join(d, f"slot{k}.who"), "w", encoding="utf8") as w:
                        w.write(f"pid {os.getpid()}  {time.strftime('%H:%M:%S')}  {label}\n")
                except OSError:
                    pass
                if told:
                    print(f"fastrender: 排队 {time.time() - t0:.0f} s 后拿到渲染名额 {k}", file=sys.stderr, flush=True)
                return k
            f.close()
        if not told:
            print(f"fastrender: {n} 个渲染名额都被占着（别的会话在出片），排队等……  {d}", file=sys.stderr, flush=True)
            told = True
        time.sleep(0.5)


def status() -> list[str]:
    """列出现在被占着的名额（谁拿着）。"""
    d = slot_dir()
    out = []
    for k in range(n_slots()):
        p = os.path.join(d, f"slot{k}.lock")
        if not os.path.exists(p):
            continue
        with open(p, "a+b") as f:
            if _try_lock(f):
                continue  # 能锁上 = 空闲（关闭文件即释放）
        who = ""
        try:
            with open(os.path.join(d, f"slot{k}.who"), encoding="utf8") as w:
                who = w.read().strip()
        except OSError:
            pass
        out.append(f"slot{k}: {who}")
    return out


if __name__ == "__main__":
    busy = status()
    print(f"{len(busy)}/{n_slots()} 个名额被占用  ({slot_dir()})")
    for line in busy:
        print("  " + line)
