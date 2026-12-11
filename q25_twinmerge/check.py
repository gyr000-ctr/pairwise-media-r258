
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

import bisect
import struct

MEM_MAX = 8192
ACCEL = 12.0
REC = struct.Struct("<QBHB")
TOL = 1000000


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("pairs", "unmatched_a", "unmatched_b", "skew_sum", "ts_xor"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))


def _decode(blob):
    """第二条参照：整块按下标取记录，配对数用二分加占用标记推进。"""
    out = []
    i = 0
    L = len(blob)
    last = -1
    while i + 12 <= L:
        ts, kind, value, pad = REC.unpack_from(blob, i)
        if pad:
            raise ValueError(1)
        if kind > 7:
            raise ValueError(2)
        if ts < last:
            raise ValueError(3)
        last = ts
        out.append(ts)
        i += 12
    return out


def exact(a_blob, b_blob):
    ats = _decode(a_blob)
    bts = _decode(b_blob)
    used = bytearray(len(bts))
    pairs = 0
    ua = 0
    skew = 0
    txx = 0
    p = 0
    n = len(bts)
    for ts in ats:
        low = ts - TOL
        k = bisect.bisect_left(bts, low)
        if k > p:
            p = k
        while p < n and used[p]:
            p += 1
        if p < n and bts[p] <= ts + TOL:
            used[p] = 1
            pairs += 1
            skew += abs(ts - bts[p])
            txx ^= ts * bts[p]
            p += 1
        else:
            ua += 1
    return {"pairs": pairs, "unmatched_a": ua, "unmatched_b": n - pairs,
            "skew_sum": skew, "ts_xor": txx}


def both(a, b, tag):
    exp = exact(a, b)
    verify(core.pair(cases.split(a, "whole"), cases.split(b, "whole")), exp,
           tag + "/整块参照")
    verify(core.pair(cases.split(a, "whole"), cases.split(b, "whole")),
           witness.pair(cases.split(a, "whole"), cases.split(b, "whole")),
           tag + "/只读参照")


def main():
    import random

    # 一、各种时序形态 × 两路各自任意切分（整块 / 逐字节 / 逐记录 / 五字节 / 随机）
    for case in ("none", "single", "dense", "sparse", "skew", "gaps", "dups", "ties"):
        a, b = cases.streams(case, 7)
        for amode, bmode, k in (("whole", "whole", 0), ("byte", "byte", 0),
                                ("record", "byte", 0), ("odd", "odd", 0),
                                ("random", "random", 5), ("random", "byte", 41)):
            verify(core.pair(cases.split(a, amode, seed=k, k=k),
                             cases.split(b, bmode, seed=k + 1, k=k)),
                   exact(a, b), "%s/%s-%s%d" % (case, amode, bmode, k))
            verify(core.pair(cases.split(a, amode, seed=k, k=k),
                             cases.split(b, bmode, seed=k + 1, k=k)),
                   witness.pair(cases.split(a, "whole"), cases.split(b, "whole")),
                   "%s/%s-%s%d/只读参照" % (case, amode, bmode, k))

    # 二、任意切分等价：短流两路切点全部组合
    a, b = cases.streams("single", 19)
    exp = exact(a, b)
    na = len(a)
    nb = len(b)
    for i in range(na + 1):
        for j in range(nb + 1):
            verify(core.pair([a[:i], a[i:]], [b[:j], b[j:]]), exp, "双切(%d,%d)" % (i, j))

    # 三、同一批记录重切后五项输出不变
    a, b = cases.streams("dense", 23)
    exp = exact(a, b)
    rnd = random.Random(31)
    for r in range(12):
        ca = sorted(rnd.sample(range(1, len(a)), 9))
        cb = sorted(rnd.sample(range(1, len(b)), 9))
        pa = []
        prev = 0
        for c in ca:
            pa.append(a[prev:c])
            prev = c
        pa.append(a[prev:])
        pb = []
        prev = 0
        for c in cb:
            pb.append(b[prev:c])
            prev = c
        pb.append(b[prev:])
        verify(core.pair(pa, pb), exp, "随机重切%d" % r)

    # 四、边界：一路为空、两路为空、流尾残记录、时间戳相同
    a, b = cases.streams("dense", 41)
    verify(core.pair([a], []), {"pairs": 0, "unmatched_a": len(a) // 12,
                                "unmatched_b": 0, "skew_sum": 0, "ts_xor": 0},
           "B 路为空")
    verify(core.pair([], [b]), {"pairs": 0, "unmatched_a": 0,
                                "unmatched_b": len(b) // 12, "skew_sum": 0,
                                "ts_xor": 0}, "A 路为空")
    tail = b"".join(cases.record(i * 1000, 1, i) for i in range(5))
    for cut in (1, 5, 11):
        exp = exact(tail, tail)
        verify(core.pair([tail + tail[:cut]], [tail]), exp, "残记录%d" % cut)

    # 五、非法记录必须被拒绝，拒绝后入口仍可用
    good_a, good_b = cases.streams("ties", 43)
    bad = [
        cases.record(1000, 1, 0, pad=1),
        cases.record(1000, 8, 0),
        cases.record(500, 2, 0) + cases.record(400, 2, 0),
    ]
    for blob in bad:
        for parts in ([blob], [blob[i:i + 3] for i in range(0, len(blob), 3)]):
            for which in (0, 1):
                try:
                    if which:
                        core.pair(parts, [])
                    else:
                        core.pair([], parts)
                    fail("非法记录未被拒绝：%r" % (blob,))
                except ValueError:
                    pass
    exp = exact(good_a, good_b)
    verify(core.pair([good_a], [good_b]), exp, "拒绝后复算")
    verify(core.pair([good_a], [good_b]), exp, "拒绝后复算2")

    # 六、资源：峰值工作内存（两路都不许整段留）
    for name, count in (("4KB", 200), ("256KB", 12000), ("4MB", 174000)):
        a, b = cases.long_stream(count, 5)
        core.reset_stats()
        got, peak = peak_of(lambda: core.pair([a], [b]))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("a", 0) != count or st.get("b", 0) != count:
            fail("%s 已消费记录数 %r/%r 期望 %d" % (name, st.get("a"), st.get("b"), count))
        if got["pairs"] + got["unmatched_a"] != count:
            fail("%s A 路记录数不守恒：%r" % (name, got))
        if got["pairs"] + got["unmatched_b"] != count:
            fail("%s B 路记录数不守恒：%r" % (name, got))

    # 七、吞吐：不低于只读参照的 ACCEL 倍
    a, b = cases.streams("bulk", 12)
    exp = exact(a, b)
    tb, tn = best_pair(lambda: witness.pair([a], [b]), lambda: core.pair([a], [b]))
    verify(core.pair([a], [b]), exp, "吞吐档")
    verify(core.pair([a], [b]), witness.pair([a], [b]), "吞吐档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))

    import bench
    bench.main()
    print("OK twinmerge 配对 %d 参照倍数 %.1f" % (exp["pairs"], ratio))
    sys.exit(0)


if __name__ == "__main__":
    main()
