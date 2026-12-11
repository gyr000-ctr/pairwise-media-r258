
"""公开检查：行为 / 不变性 / 边界 / 资源 / 吞吐，与两条只读参照同时比对。"""
import gc
import sys
import time
import tracemalloc

import cases
import core
import witness


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """两条实现交错计时各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak

import struct
import zlib

MEM_MAX = 65536
ACCEL = 20.0
LIMIT = 16


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("n", "pairs", "sum", "mode", "hist_crc"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))


def exact(blob):
    """第二条参照：整块按下标前进，先解出记录再按计数累加。"""
    counts = [0] * LIMIT
    n = 0
    pairs = 0
    total = 0
    last = -1
    i = 0
    L = len(blob)
    while i + 1 < L:
        value = blob[i]
        if value >= LIMIT:
            raise ValueError(1)
        i += 1
        shift = 0
        acc = 0
        while True:
            if i >= L:
                return _finish(counts, n, pairs, total)
            b = blob[i]
            i += 1
            if shift == 0:
                acc = b & 0x7F
            elif shift == 7:
                acc |= (b & 0x7F) << 7
            else:
                raise ValueError(2)
            if b & 0x80:
                shift += 7
                continue
            break
        if not acc:
            raise ValueError(3)
        counts[value] += acc
        n += acc
        total += value * acc
        pairs += acc - 1
        if last == value:
            pairs += 1
        last = value
    return _finish(counts, n, pairs, total)


def _finish(counts, n, pairs, total):
    mode = -1
    if n:
        best = -1
        for v in range(LIMIT):
            if counts[v] > best:
                best = counts[v]
                mode = v
    return {"n": n, "pairs": pairs, "sum": total, "mode": mode,
            "hist_crc": zlib.crc32(struct.pack("<%dI" % LIMIT, *counts)) & 0xFFFFFFFF}


def both(raw, parts, tag):
    verify(core.analyze(parts), exact(raw), tag + "/整块参照")
    verify(core.analyze(parts), witness.analyze(parts), tag + "/只读参照")


def main():
    import random

    # 一、各种游程分布 × 任意切分（整块 / 逐字节 / 两字节 / 随机）
    for case in ("none", "single", "flat", "ramp", "noise", "spiky", "wide", "edge"):
        raw, _exp = cases.stream(case, 7)
        for mode, k in (("whole", 0), ("byte", 0), ("pairs", 0),
                        ("random", 3), ("random", 29)):
            both(raw, cases.split(raw, mode, seed=k, k=k), "%s/%s%d" % (case, mode, k))

    # 二、任意切分等价：短流枚举全部两个切点
    raw, _exp = cases.stream("edge", 19)
    exp = exact(raw)
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            verify(core.analyze([raw[:i], raw[i:j], raw[j:]]), exp, "切点(%d,%d)" % (i, j))

    # 三、同一批样本重切后五项输出不变（跨记录相邻关系不丢不重）
    body, _exp = cases.stream("noise", 23)
    exp = exact(body)
    rnd = random.Random(31)
    for r in range(20):
        cuts = sorted(rnd.sample(range(1, len(body)), 9))
        parts = []
        prev = 0
        for c in cuts:
            parts.append(body[prev:c])
            prev = c
        parts.append(body[prev:])
        verify(core.analyze(parts), exp, "随机重切%d" % r)

    # 四、边界：空流、单样本、计数两端、值两端、流尾未完成记录
    zero = {"n": 0, "pairs": 0, "sum": 0, "mode": -1,
            "hist_crc": zlib.crc32(struct.pack("<%dI" % LIMIT, *([0] * LIMIT))) & 0xFFFFFFFF}
    verify(core.analyze([]), zero, "空流")
    verify(core.analyze([b""]), zero, "空片段")
    for blob in (b"\x05", b"\x05\x80", b"\x0f\xff", b"\x00\x81"):
        exp = exact(blob)
        verify(core.analyze([blob]), exp, "残记录%r" % (blob,))
        verify(core.analyze([blob[i:i + 1] for i in range(len(blob))]), exp,
               "残记录逐字节%r" % (blob,))

    # 五、非法记录必须被拒绝，拒绝后入口仍可用
    bad = [b"\x10\x01", b"\xff\x01", b"\x05\x00", b"\x05\x80\x80\x01",
           b"\x00\x81\x81\x01", b"\x05\x00\x00"]
    for blob in bad:
        for parts in ([blob], [blob[i:i + 1] for i in range(len(blob))]):
            try:
                core.analyze(parts)
                fail("非法记录未被拒绝：%r" % (blob,))
            except ValueError:
                pass
    good, _exp = cases.stream("spiky", 41)
    exp = exact(good)
    verify(core.analyze([good]), exp, "拒绝后复算")
    verify(core.analyze([good]), exp, "拒绝后复算2")

    # 六、资源：峰值工作内存（样本不展开，也不物化整段）
    base, _exp = cases.stream("many", 5)
    for name, size in (("4KB", 4096), ("256KB", 1 << 18), ("4MB", 4 << 20)):
        blob = (base * (size // len(base) + 1))[:size]
        core.reset_stats()
        got, peak = peak_of(lambda: core.analyze([blob]))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("bytes", 0) != len(blob):
            fail("%s 已消费字节 %r != %d" % (name, st.get("bytes"), len(blob)))
        if st.get("samples", 0) != got["n"]:
            fail("%s 样本计数与自报不一致" % name)

    # 七、吞吐：不低于只读参照的 ACCEL 倍
    perf, exp = cases.stream("bulk", 12)
    tb, tn = best_pair(lambda: witness.analyze([perf]), lambda: core.analyze([perf]))
    verify(core.analyze([perf]), exact(perf), "吞吐档")
    verify(core.analyze([perf]), witness.analyze([perf]), "吞吐档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))

    import bench
    bench.main()
    print("OK histoinv 样本 %d 参照倍数 %.1f" % (exp[0], ratio))
    sys.exit(0)


if __name__ == "__main__":
    main()
