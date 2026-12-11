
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

import zlib

MEM_MAX = 1 << 20
ACCEL = 20.0


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("applied", "shadowed", "runs", "covered", "digest", "skipped"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))


def exact(shards):
    """第二条参照：逐字节涂色到坐标缓冲，再从缓冲上数连续段。"""
    seen = set()
    edits = []
    skipped = 0
    for sid, items in shards:
        if sid in seen:
            skipped += 1
            continue
        seen.add(sid)
        for k, (off, blob) in enumerate(items):
            edits.append((off, sid, k, blob))
    if not edits:
        return {"applied": 0, "shadowed": 0, "runs": 0, "covered": 0,
                "digest": 0, "skipped": skipped}
    edits.sort(key=lambda e: (e[0], e[1], e[2]))
    end = max(e[0] + len(e[3]) for e in edits)
    buf = bytearray(end)
    mark = bytearray(end)
    total = 0
    applied = 0
    for off, _sid, _k, blob in edits:
        hit = False
        for k, b in enumerate(blob):
            p = off + k
            total += 1
            if not mark[p]:
                mark[p] = 1
                buf[p] = b
                hit = True
        if hit:
            applied += 1
    runs = 0
    covered = 0
    digest = 0
    i = 0
    while i < end:
        if mark[i]:
            j = i
            while j < end and mark[j]:
                j += 1
            runs += 1
            covered += j - i
            digest ^= zlib.crc32(buf[i:j]) & 0xFFFFFFFF
            i = j
        else:
            i += 1
    return {"applied": applied, "shadowed": total - covered, "runs": runs,
            "covered": covered, "digest": digest & 0xFFFFFFFF, "skipped": skipped}


def both(sh, tag):
    exp = exact(sh)
    verify(core.merge(sh), exp, tag + "/坐标参照")
    verify(core.merge(sh), witness.merge(sh), tag + "/只读参照")


def main():
    import random

    # 一、各种分片形态（含跨分片重叠、紧邻成段、整段重放）
    for case in ("none", "single", "gapped", "adjacent", "overlap", "full",
                 "ragged", "wide", "replay"):
        sh, _ne = cases.shards(case, 7)
        both(sh, case)

    # 二、到达顺序无关：同一批分片任意打乱后六项输出逐项相同
    for case in ("gapped", "overlap", "full", "wide"):
        sh, _ne = cases.shards(case, 13)
        exp = exact(sh)
        rnd = random.Random(13)
        for r in range(5):
            mixed = list(sh)
            rnd.shuffle(mixed)
            verify(core.merge(mixed), exp, "%s/打乱%d" % (case, r))

    # 三、整段重放幂等：重放的副本只增加跳过计数，其余五项不变
    sh, ne = cases.shards("replay", 17)
    base = sh[:len(sh) // 2]
    exp = exact(base)
    got = core.merge(base + list(base))
    exp = dict(exp)
    exp["skipped"] = len(base)
    verify(got, exp, "整段重放")
    if got["skipped"] != len(base):
        fail("整段重放跳过数 %r 期望 %d" % (got.get("skipped"), len(base)))

    # 四、边界：坐标空间两端、满长 blob、空分片、4096 个分片
    edge = [
        (0, [(0, b"\x00")]),
        (1, [(4194303, b"\xff")]),
        (2, [(0, b"\x11" * 4096)]),
        (3, []),
        (4, [(4096, b"\x22" * 4096), (8192, b"\x33")]),
    ]
    both(edge, "坐标两端")
    many = [(k, [(k * 64, bytes([k & 0xFF]) * 16)]) for k in range(4096)]
    both(many, "满 4096 分片")

    # 五、非法输入必须被拒绝，拒绝后入口仍可用
    bad = [
        [(-1, [(0, b"\x00")])],
        [(4096, [(0, b"\x00")])],
        [(0, [(0, b"")])],
        [(0, [(4194304, b"\x01")])],
        [(0, [(4194290, b"\x01" * 20)])],
        [(0, [(32, b"\x01"), (16, b"\x02")])],
        [(0, [(16, b"\x01" * 8), (20, b"\x02")])],
        [(0, [])] * 4097,
    ]
    for k, sh in enumerate(bad):
        try:
            core.merge(sh)
            fail("非法分片 %d 未被拒绝" % k)
        except ValueError:
            pass
    good, _ne = cases.shards("gapped", 31)
    exp = exact(good)
    verify(core.merge(good), exp, "拒绝后复算")
    verify(core.merge(good), exp, "拒绝后复算2")

    # 六、资源：峰值工作内存
    for name, case in (("64KB", "ragged"), ("1MB", "wide"), ("4MB", "region")):
        sh, _ne = cases.shards(case, 5)
        core.reset_stats()
        got, peak = peak_of(lambda: core.merge(sh))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("calls", 0) != 1:
            fail("%s 调用计数 %r" % (name, st.get("calls")))
    # 覆盖字节与遮蔽字节守恒
    sh, _ne = cases.shards("overlap", 41)
    got = core.merge(sh)
    total = sum(len(b) for _sid, items in sh for _o, b in items)
    if got["covered"] + got["shadowed"] != total:
        fail("覆盖 %r + 遮蔽 %r 不等于输入总字节 %d"
             % (got["covered"], got["shadowed"], total))

    # 七、吞吐：不低于只读参照的 ACCEL 倍
    bulk, _ne = cases.shards("bulk", 12)
    exp = exact(bulk)
    tb, tn = best_pair(lambda: witness.merge(bulk), lambda: core.merge(bulk))
    verify(core.merge(bulk), exp, "吞吐档")
    verify(core.merge(bulk), witness.merge(bulk), "吞吐档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))

    import bench
    bench.main()
    print("OK sharddelta 编辑 %d 参照倍数 %.1f" % (exp["applied"], ratio))
    sys.exit(0)


if __name__ == "__main__":
    main()
