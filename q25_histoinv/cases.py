
"""游程编码样本流语料（按种子生成；验收侧另有未公开的畸形记录）。

线格式：一条记录 = 样本值 1 字节（0..15）+ 计数（无符号 LEB128，1..2 字节，取值 1..16383），
记录依次紧邻、没有分隔符；一条记录表示该样本值连续出现 count 次。
流尾没写完的记录是未完成记录。
"""
import random

LIMIT = 16
MAXCOUNT = 16383
PUBLIC = ("none", "single", "flat", "ramp", "noise", "spiky", "wide", "edge",
          "many", "bulk")


def record(value, count):
    out = bytearray([value])
    while True:
        low = count & 0x7F
        count >>= 7
        if count:
            out.append(low | 0x80)
        else:
            out.append(low)
            return bytes(out)


def encode(records):
    return b"".join(record(v, c) for v, c in records)


def expected(records):
    """按记录直接算出样本数、等值相邻对数、样本和。"""
    n = 0
    pairs = 0
    total = 0
    last = -1
    for v, c in records:
        n += c
        total += v * c
        pairs += c - 1
        if last == v:
            pairs += 1
        last = v
    return n, pairs, total


def stream(case="noise", seed=7):
    """返回 (字节串, (样本数, 等值相邻对数, 样本和))。"""
    rnd = random.Random(seed)
    if case == "none":
        return b"", (0, 0, 0)
    if case == "single":
        recs = [(5, 1)]
    elif case == "flat":
        recs = [(9, 3 + i % 7) for i in range(300)]
    elif case == "ramp":
        recs = [(i % 16, 1) for i in range(1200)]
    elif case == "noise":
        recs = [(rnd.randrange(LIMIT), 1 + rnd.randrange(300)) for _ in range(400)]
    elif case == "spiky":
        recs = []
        for _ in range(500):
            r = rnd.random()
            if r < 0.5:
                recs.append((3, 1 + rnd.randrange(40)))
            elif r < 0.85:
                recs.append((11, 1 + rnd.randrange(200)))
            else:
                recs.append((rnd.randrange(LIMIT), 1 + rnd.randrange(8)))
    elif case == "wide":
        recs = [(rnd.randrange(LIMIT), MAXCOUNT - rnd.randrange(4000))
                for _ in range(40)]
    elif case == "edge":
        recs = [(0, 1), (15, 127), (0, 128), (15, MAXCOUNT), (15, 1), (0, 2)]
    elif case == "many":
        recs = [(rnd.randrange(LIMIT), 1) for _ in range(3000)]
    elif case == "bulk":
        recs = [(rnd.randrange(LIMIT), 2048) for _ in range(512)]
    else:
        raise ValueError(case)
    return encode(recs), expected(recs)


def split(data, mode="whole", seed=7, k=2):
    """把字节串切片：whole / byte / pairs / random。"""
    n = len(data)
    if mode == "whole":
        return [data]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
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
