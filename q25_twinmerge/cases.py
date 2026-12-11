
"""双流时间戳记录语料（按种子生成；验收侧另有未公开的畸形记录）。

一条记录 12 字节：时间戳 u64 小端、类型 u8（0..7）、取值 u16 小端、保留字节 u8（必须为 0）。
两路记录各自按时间戳非降序排列，按任意粒度切块送达；流尾没写完的记录是未完成记录。
配对的容差是 1000000 纳秒。
"""
import random
import struct

REC = struct.Struct("<QBHB")
TOL = 1000000
PUBLIC = ("none", "single", "dense", "sparse", "skew", "gaps", "dups", "ties",
          "bulk")


def record(ts, kind, value=0, pad=0):
    return REC.pack(ts, kind, value, pad)


def encode(recs):
    return b"".join(REC.pack(ts, kind, value, 0) for ts, kind, value in recs)


def _walk(rnd, n, step, jitter, start=0):
    ts = start
    out = []
    for i in range(n):
        out.append((ts, i % 8, rnd.randrange(65536)))
        ts += step + rnd.randrange(-jitter, jitter + 1)
    return out


def _gappy(rnd, n, step, jitter):
    ts = 0
    out = []
    for i in range(n):
        out.append((ts, i % 8, rnd.randrange(65536)))
        ts += step + rnd.randrange(0, jitter)
        if i % 17 == 16:
            ts += 7 * step
    return out


def streams(case="dense", seed=7):
    """返回 (A 路字节串, B 路字节串)。"""
    rnd = random.Random(seed)
    if case == "none":
        return b"", b""
    if case == "single":
        return record(500, 1, 7), record(900, 2, 9)
    if case == "dense":
        a = _walk(rnd, 240, 1000000, 400000)
        b = _walk(rnd, 230, 1000000, 400000, 300000)
    elif case == "sparse":
        a = _walk(rnd, 120, 5000000, 900000)
        b = _walk(rnd, 100, 5000000, 900000, 2000000)
    elif case == "skew":
        a = _walk(rnd, 150, 1000000, 150000)
        b = _walk(rnd, 150, 1000000, 150000, 1200000)
    elif case == "gaps":
        a = _gappy(rnd, 160, 800000, 300000)
        b = _gappy(rnd, 150, 800000, 300000)
    elif case == "dups":
        a = []
        for i in range(60):
            for _ in range(2):
                a.append((i * 400000, i % 8, i))
        b = []
        for i in range(55):
            for _ in range(3):
                b.append((i * 400000 + 200000, (i + 3) % 8, i))
    elif case == "ties":
        a = [(i * 1000000, i % 8, i) for i in range(80)]
        b = [(i * 1000000, (i + 5) % 8, i * 2) for i in range(70)]
    elif case == "bulk":
        a = _walk(rnd, 2400, 1000000, 300000)
        b = _walk(rnd, 2400, 1000000, 300000, 200000)
    else:
        raise ValueError(case)
    return encode(a), encode(b)


def long_stream(count=40000, seed=5):
    """大档位两路记录（时间戳按固定步长推进，用于规模与内存档）。"""
    a = []
    b = []
    ts = 0
    for i in range(count):
        a.append((ts, i % 8, i & 0xFFFF))
        b.append((ts + 500, (i + 1) % 8, (i * 7) & 0xFFFF))
        ts += 1000
    return encode(a), encode(b)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切片：whole / byte / record（每条记录后切一刀）/ random。"""
    n = len(data)
    if mode == "whole":
        return [data]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "record":
        return [data[i:i + 12] for i in range(0, n, 12)] or [b""]
    if mode == "odd":
        return [data[i:i + 5] for i in range(0, n, 5)] or [b""]
    if mode == "random":
        if n < 2:
            return [data]
        rnd = random.Random(seed)
        cuts = sorted(rnd.sample(range(1, n), min(k, n - 1)))
        out = []
        prev = 0
        for c in cuts:
            out.append(data[prev:c])
            prev = c
        out.append(data[prev:])
        return out
    raise ValueError(mode)
