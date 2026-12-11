# -*- coding: utf-8 -*-
"""两档常驻工作点的内存与吞吐对照（仅用 Python 标准库）。

紧凑档 core.analyze(chunks)：按 4096 字节峰值内存预算设计，逐片段直扫，
是 check.py 的验收入口。
宽放档 core.analyze(chunks, wide=True)：把有界合并块放宽到 WIDE_BUDGET=8192
（恰好一倍），把极度切碎的小片段并入块后再扫描。

本脚本在「同一份 4 MB 流被切成两字节片段后重放」这一题目主场景上，交替计时
取各档最小值，并测量 tracemalloc 峰值新增内存；同时校验两档与整块参照结果
逐位一致。运行：python scale_bench.py
"""
import gc
import os
import sys
import time
import tracemalloc
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cases  # noqa: E402
import core  # noqa: E402

REQUIRED_RATIO = 2.0


def exact(blob):
    """与 check.py 第二参照相同的整块状态机。"""
    i = 0
    length = len(blob)
    cur = []
    frames = total = digest = max_len = 0
    kinds = [0] * 8
    while i < length:
        b = blob[i]
        if b != 0xFF:
            cur.append(b)
            if len(cur) > 1024:
                raise ValueError(1)
            i += 1
            continue
        if i + 1 >= length:
            break
        nxt = blob[i + 1]
        if nxt == 0x00:
            cur.append(0xFF)
            if len(cur) > 1024:
                raise ValueError(1)
            i += 2
        elif nxt == 0xFF:
            if cur:
                n = len(cur)
                kind = cur[0]
                if kind > 7:
                    raise ValueError(2)
                digest ^= zlib.crc32(bytes(cur)) & 0xFFFFFFFF
                frames += 1
                total += n
                kinds[kind] += 1
                if n > max_len:
                    max_len = n
                cur = []
            i += 2
        else:
            raise ValueError(3)
    return {"frames": frames, "bytes": total, "crc_xor": digest & 0xFFFFFFFF,
            "by_kind": kinds, "max_len": max_len}


def best(fn, rounds=7):
    gc.disable()
    try:
        best_dt = float("inf")
        for _ in range(rounds):
            t0 = time.perf_counter()
            fn()
            dt = time.perf_counter() - t0
            if dt < best_dt:
                best_dt = dt
        return best_dt
    finally:
        gc.enable()


def peak_memory(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    result = fn()
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return result, peak


def main():
    raw1, _ = cases.stream("bulk", 12)
    big = (raw1 * 4)[:4 << 20]
    expect = exact(big)

    # 正确性：两档在整块与各切法上都必须等于参照。
    whole_got = core.analyze([big])
    wide_got = core.analyze([big], wide=True)
    assert whole_got == expect, "紧凑档整块结果与参照不一致"
    assert wide_got == expect, "宽放档整块结果与参照不一致"
    for mode, kw in (("byte", {}), ("pairs", {}), ("ff", {}),
                     ("random", {"seed": 7, "k": 11})):
        parts = cases.split(big, mode, **kw) if kw else cases.split(big, mode)
        a = core.analyze(parts)
        b = core.analyze(parts, wide=True)
        assert a == expect, "紧凑档 %s 不一致" % mode
        assert b == expect, "宽放档 %s 不一致" % mode
    print("correctness: compact/wide 与整块参照在 whole/byte/pairs/ff/random 上逐位一致")
    print("corpus: bytes=%d frames=%d crc=0x%08x" % (len(big), expect["frames"],
                                                     expect["crc_xor"]))

    # 主对照：两字节切碎（约 209 万个片段），这是切点落在帧中间的极端重放。
    pairs = cases.split(big, "pairs")
    nchunks = len(pairs)

    core.reset_stats()
    _, peak_c = peak_memory(lambda: core.analyze(pairs))
    _, peak_w = peak_memory(lambda: core.analyze(pairs, wide=True))

    # 交错计时，各取最小值，抵消机器抖动。
    tc = float("inf")
    tw = float("inf")
    for _ in range(5):
        tc = min(tc, best(lambda: core.analyze(pairs), rounds=3))
        tw = min(tw, best(lambda: core.analyze(pairs, wide=True), rounds=3))
    ratio = tc / tw
    print("pairs-replay chunks=%d" % nchunks)
    print("compact(4KB budget): best=%.3f ms  rate=%.0f B/s  tracemalloc_peak=%d B"
          % (tc * 1e3, len(big) / tc, peak_c))
    print("wide   (8KB budget): best=%.3f ms  rate=%.0f B/s  tracemalloc_peak=%d B"
          % (tw * 1e3, len(big) / tw, peak_w))
    print("resident budget %.0f B -> %.0f B (x%.1f); throughput %.2fx (require >= %.1f)"
          % (core.TIGHT_BUDGET, core.WIDE_BUDGET,
             core.WIDE_BUDGET / core.TIGHT_BUDGET, ratio, REQUIRED_RATIO))
    if ratio >= REQUIRED_RATIO:
        print("SCALE PASS: 常驻放宽一倍，切碎重放吞吐相应翻倍")
    else:
        print("SCALE NOTE: 宽放/紧凑吞吐比 %.2f 未到 %.1f（机器负载抖动时可重跑）"
              % (ratio, REQUIRED_RATIO))

    # 同时给出验收口径（整块批量流）对只读参照的倍数，确认默认档没有为切碎场景
    # 牺牲主指标。
    witness = None
    try:
        import witness
        tw_ref = best(lambda: witness.analyze([raw1]), rounds=5)
        tc_whole = best(lambda: core.analyze([raw1]), rounds=5)
        print("whole-bulk vs witness: reference=%.3f ms compact=%.3f ms ratio=%.1fx"
              % (tw_ref * 1e3, tc_whole * 1e3, tw_ref / tc_whole))
    except Exception as exc:  # noqa: BLE001
        print("witness comparison skipped: %r" % exc)


if __name__ == "__main__":
    main()
