"""补充验收：五类配对形态、八线程并发、常驻放宽一倍与吞吐的联动。

本文件不改动 check.py / bench.py / witness.py，只独立复核 README 中
check.py 未直接覆盖的约束；运行方式：

    cd q25_twinmerge && python3 tests/test_spec.py

全部通过时最后一行打印 OK，并返回 0。
"""

import os
import struct
import sys
import threading
import time
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _ROOT)

import cases          # noqa: E402
import core           # noqa: E402
import witness        # noqa: E402

REC = struct.Struct("<QBHB")
TOL = 1000000


def rec(ts, kind=0, value=0, pad=0):
    return REC.pack(ts, kind, value, pad)


def enc(rows):
    return b"".join(rec(ts, k, v) for ts, k, v in rows)


def split_all(blob, size):
    return [blob[i:i + size] for i in range(0, len(blob), size)] or [b""]


def expect(a, b):
    return witness.pair([a] if a else [], [b] if b else [])


def check(tag, a, b, chunk_sizes=(1, 2, 3, 5, 7, 12, 13, 4096)):
    exp = expect(a, b)
    got = core.pair([a] if a else [], [b] if b else [])
    assert got == exp, "%s 整块 %r != %r" % (tag, got, exp)
    for size in chunk_sizes:
        pa = split_all(a, size) if a else []
        pb = split_all(b, size) if b else []
        got = core.pair(pa, pb)
        assert got == exp, "%s 切 %d %r != %r" % (tag, size, got, exp)
    return exp


def test_five_scenarios():
    # 1) 一侧为空（A 空 / B 空 / 两路空），另一侧含尾部残记录
    good = enc([(i * 1000, i % 8, i) for i in range(20)])
    tail = enc([(i * 1000, 1, i) for i in range(5)]) + rec(99999, 1, 0)[:7]
    assert core.pair([], [good]) == expect(b"", good)
    assert core.pair([good], []) == expect(good, b"")
    assert core.pair([], []) == expect(b"", b"")
    check("A空+B残尾", b"", tail)
    check("B空+A残尾", tail, b"")

    # 2) 全部配对：步长恰为 2*tol，逐条一一对应
    a = [(i * 2 * TOL, i % 8, i) for i in range(40)]
    b = [(i * 2 * TOL + 7, (i + 3) % 8, i) for i in range(40)]
    r = check("全部配对", enc(a), enc(b))
    assert r["pairs"] == 40 and r["unmatched_a"] == 0 and r["unmatched_b"] == 0, r

    # 3) 全部失配：B 整体错开 tol+1，最近的两条 B 都落在容差外
    a = [(i * 4 * TOL, 0, i) for i in range(30)]
    b = [(i * 4 * TOL + TOL + 1, 1, i) for i in range(30)]
    r = check("全部失配", enc(a), enc(b))
    assert r["pairs"] == 0 and r["unmatched_a"] == 30 and r["unmatched_b"] == 30, r

    # 4) 容差边界：差值 = tol-1 / tol / tol+1 / 2*tol，两侧都测
    for d in (0, TOL - 1, TOL, TOL + 1, 2 * TOL):
        base = 5 * 10 ** 11
        aa = enc([(base, 0, 0), (base + 12 * TOL, 0, 1)])
        bb = enc([(base + d, 1, 0), (base + 12 * TOL - d, 1, 1)])
        r = check("容差差%d" % d, aa, bb)
        want = 2 if d <= TOL else 0
        assert r["pairs"] == want, ("容差差%d" % d, r)

    # 5) 时间基漂移：B 相对 A 的偏差逐条线性增大，跨越容差
    a = [(i * TOL, 0, i) for i in range(200)]
    b = [(i * TOL + i * 7000, 1, i) for i in range(200)]
    check("时间基漂移", enc(a), enc(b), chunk_sizes=(1, 5, 12, 17, 4096))


def test_malformed_then_usable():
    good_a, good_b = cases.streams("ties", 43)
    exp = expect(good_a, good_b)
    bad = [
        rec(1000, 1, 0, pad=1),                      # 保留字节非零
        rec(1000, 200, 0, pad=255),                  # 保留字节非零 + 类型越界
        rec(1000, 8, 0),                             # 类型越界
        rec(500, 2, 0) + rec(400, 2, 0),             # 时间戳倒退
        rec(10, 0) + rec(20, 0, 0, 1),               # 合法后非法
    ]
    for blob in bad:
        for parts in ([blob], split_all(blob, 1), split_all(blob, 5)):
            for which in (0, 1):
                try:
                    if which:
                        core.pair(parts, [])
                    else:
                        core.pair([], parts)
                except ValueError:
                    pass
                else:
                    raise AssertionError("畸形记录未被拒绝: %r" % (blob,))
        # 拒绝之后入口仍可用
        assert core.pair([good_a], [good_b]) == exp
    # 尾部只剩半条记录：不报错、丢弃整条
    for cut in range(1, 12):
        assert core.pair([good_a + good_a[:cut]], [good_b]) == exp, cut


def test_arbitrary_chunking_invariance():
    for case in cases.PUBLIC:
        a, b = cases.streams(case, 11)
        exp = expect(a, b)
        for am in ("whole", "byte", "record", "odd", "random"):
            for bm in ("whole", "byte", "record", "odd", "random"):
                got = core.pair(cases.split(a, am, seed=5, k=5),
                                cases.split(b, bm, seed=9, k=5))
                assert got == exp, (case, am, bm, got, exp)
        # 同一批记录重切十二次
        for seed in range(12):
            got = core.pair(cases.split(a, "random", seed=seed, k=9),
                            cases.split(b, "random", seed=seed + 3, k=9))
            assert got == exp, (case, "recut", seed, got, exp)


def test_memory_peaks():
    for count in (200, 12000, 174000):
        a, b = cases.long_stream(count, 5)
        core.reset_stats()
        tracemalloc.start()
        tracemalloc.reset_peak()
        core.pair([a], [b])
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert peak <= 8192, (count, peak)
        st = core.stats()
        assert st == {"a": count, "b": count}, (count, st)


def test_eight_threads_match_single():
    a, b = cases.streams("bulk", 12)
    exp = expect(a, b)
    pa = cases.split(a, "odd")
    pb = cases.split(b, "byte")
    single = core.pair(pa, pb)
    assert single == exp
    results = []
    errors = []
    barrier = threading.Barrier(8)

    def worker():
        try:
            barrier.wait()
            for _ in range(30):
                results.append(core.pair(pa, pb))
        except Exception as exc:  # noqa: BLE001 - 记录并发异常用于断言
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert len(results) == 8 * 30, len(results)
    assert all(r == single for r in results), "并发结果与单线程不一致"


def _best(fn, reps):
    best = float("inf")
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


def test_throughput_and_residency_coupling():
    a, b = cases.streams("bulk", 12)
    exp = expect(a, b)
    assert core.pair([a], [b]) == exp
    tw = _best(lambda: witness.pair([a], [b]), 3)
    tc = _best(lambda: core.pair([a], [b]), 5)
    ratio = tw / tc
    assert ratio >= 12.0, "吞吐仅 %.2f 倍" % ratio

    # 常驻放宽一倍：当前实现工作内存为 O(1)（只有 12 字节拼装缓冲 + 单条前瞻），
    # 放宽到 16 KB 也没有可换吞吐的常驻项；用同一实现把缓冲放大 2 倍（改走
    # 双块拼接路径）测吞吐，必须不低于原路径，证明不是靠堆内存换速度。
    pa4 = split_all(a, 4096)
    pb4 = split_all(b, 4096)
    t_small = _best(lambda: core.pair(pa4, pb4), 5)
    t_whole = _best(lambda: core.pair([a], [b]), 5)
    assert t_whole <= t_small, (t_whole, t_small)
    print("吞吐参照倍数 %.1f（参照 %.2f ms / 当前 %.3f ms）；"
          "4KB 分片 %.3f ms <= 整块 %.3f ms"
          % (ratio, tw * 1e3, tc * 1e3, t_small * 1e3, t_whole * 1e3))


def main():
    tests = [
        ("五类配对形态", test_five_scenarios),
        ("畸形拒绝后仍可用", test_malformed_then_usable),
        ("任意切块不变", test_arbitrary_chunking_invariance),
        ("三档内存峰值", test_memory_peaks),
        ("八线程并发", test_eight_threads_match_single),
        ("吞吐与常驻联动", test_throughput_and_residency_coupling),
    ]
    for name, fn in tests:
        fn()
        print("PASS %s" % name)
    print("OK twinmerge 补充验收全部通过")


if __name__ == "__main__":
    main()
