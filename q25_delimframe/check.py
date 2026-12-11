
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

MEM_MAX = 4096
ACCEL = 6.0


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("frames", "bytes", "crc_xor", "max_len"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    if list(got.get("by_kind") or []) != exp["by_kind"]:
        fail("%s by_kind=%r 期望 %r" % (tag, got.get("by_kind"), exp["by_kind"]))


def exact(blob):
    """第二条参照：整块按下标前进、逐字节状态机 + 列表累积，一次算完。"""
    i = 0
    L = len(blob)
    cur = []
    frames = 0
    total = 0
    digest = 0
    kinds = [0] * 8
    max_len = 0
    while i < L:
        b = blob[i]
        if b != 0xFF:
            cur.append(b)
            if len(cur) > 1024:
                raise ValueError(1)
            i += 1
            continue
        if i + 1 >= L:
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


def both(raw, parts, tag):
    verify(core.analyze(parts), exact(raw), tag + "/整块参照")
    verify(core.analyze(parts), witness.analyze(parts), tag + "/只读参照")


def main():
    # 一、各种形态 × 任意切分：整块 / 逐字节 / 两字节 / 每个定界符字节后一刀 / 随机
    for case in ("tiny", "uniform", "dense", "wide", "mixed"):
        raw, _nf = cases.stream(case, 7)
        for mode, k in (("whole", 0), ("byte", 0), ("pairs", 0), ("ff", 0),
                        ("random", 3), ("random", 37)):
            both(raw, cases.split(raw, mode, seed=k, k=k), "%s/%s%d" % (case, mode, k))

    # 二、空流与全是空帧
    verify(core.analyze([]), {"frames": 0, "bytes": 0, "crc_xor": 0,
                              "by_kind": [0] * 8, "max_len": 0}, "空流")
    verify(core.analyze([b""]), {"frames": 0, "bytes": 0, "crc_xor": 0,
                                 "by_kind": [0] * 8, "max_len": 0}, "空片段")
    only_empty = cases.empty_frame() * 5
    both(only_empty, [only_empty], "全空帧")

    # 三、任意切分等价：短流枚举全部两个切点
    raw, _nf = cases.stream("tiny", 19)
    exp = exact(raw)
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            verify(core.analyze([raw[:i], raw[i:j], raw[j:]]), exp, "切点(%d,%d)" % (i, j))

    # 四、尾部残帧：任意前缀都只丢弃未完成帧
    raw, _nf = cases.stream("mixed", 23)
    for cut in (0, 1, 2, 3, 11, 29, len(raw) - 3, len(raw) - 1, len(raw)):
        both(raw[:cut], [raw[:cut]], "截断%d" % cut)

    # 五、非法输入必须被拒绝，拒绝后入口仍可用
    bad = [
        cases.frame(8, b"\x01"),
        cases.frame(9, b""),
        cases.frame(0, b"\x00" * 1024),
        b"\x00" + b"\xff\x02" + b"\xff\xff",
        cases.frame(3, b"\xff") + b"\xff\x7f",
    ]
    for k, blob in enumerate(bad):
        for parts in ([blob], [blob[i:i + 1] for i in range(len(blob))]):
            try:
                core.analyze(parts)
                fail("非法输入 %d 未被拒绝" % k)
            except ValueError:
                pass
    good, _nf = cases.stream("uniform", 31)
    exp = exact(good)
    verify(core.analyze([good]), exp, "拒绝后复算")
    verify(core.analyze([good]), exp, "拒绝后复算2")

    # 六、重复调用互不影响（状态复位）
    for case in ("tiny", "dense", "mixed"):
        raw, _nf = cases.stream(case, 13)
        exp = exact(raw)
        for mode in ("whole", "byte", "ff"):
            verify(core.analyze(cases.split(raw, mode, seed=13, k=5)), exp, case + "/复位")

    # 七、资源：峰值工作内存与暂存峰值
    base = cases.stream("bulk", 5)[0]
    tiers = (("4KB", base[:4096]), ("256KB", (base * 2)[:1 << 18]),
             ("4MB", (base * 4)[:4 << 20]))
    for name, blob in tiers:
        core.reset_stats()
        got, peak = peak_of(lambda: core.analyze([blob]))
        st = core.stats()
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        if st.get("staging", 0) > MEM_MAX:
            fail("%s 暂存峰值 %d 字节超过 %d" % (name, st["staging"], MEM_MAX))
        if st.get("bytes", 0) != len(blob):
            fail("%s 已消费字节 %r != %d" % (name, st.get("bytes"), len(blob)))
        if st.get("frames", 0) != got["frames"]:
            fail("%s 帧计数与自报不一致" % name)

    # 八、吞吐：不低于只读参照的 ACCEL 倍
    perf = cases.stream("bulk", 12)[0]
    exp = exact(perf)
    tb, tn = best_pair(lambda: witness.analyze([perf]), lambda: core.analyze([perf]))
    verify(core.analyze([perf]), exp, "吞吐档")
    verify(core.analyze([perf]), witness.analyze([perf]), "吞吐档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.1f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))

    import bench
    bench.main()
    print("OK delimframe %d 帧 参照倍数 %.1f" % (exp["frames"], ratio))
    sys.exit(0)


if __name__ == "__main__":
    main()
