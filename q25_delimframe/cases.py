
"""定界符帧流语料（按种子生成；验收侧另有未公开的畸形流）。

线格式：一帧 = 帧体 + 两字节定界符 FF FF；帧体内每个 FF 字节写成 FF 00，其余字节原样。
帧体解码后首字节是通道号（0..7），其后是载荷；解码后帧体长度不得超过 1024。
两个定界符紧邻时是空帧，空帧不参与统计。末尾没有闭合定界符的残字节是未完成帧。
"""
import random

MAXBODY = 1024
PUBLIC = ("none", "tiny", "uniform", "dense", "wide", "mixed", "long", "bulk")


def frame(kind, payload):
    return (bytes([kind]) + bytes(payload)).replace(b"\xff", b"\xff\x00") + b"\xff\xff"


def empty_frame():
    return b"\xff\xff"


def stream(case="mixed", seed=7):
    """返回 (字节串, 帧数)。"""
    rnd = random.Random(seed)
    parts = []
    n = 0
    if case == "none":
        return b"", 0
    if case == "tiny":
        for kind, pay in ((0, b""), (7, b"\x01"), (3, b"\xff"), (5, b"\x00")):
            parts.append(frame(kind, pay))
        return b"".join(parts), 4
    if case == "uniform":
        for i in range(180):
            pay = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 40)))
            parts.append(frame(i % 8, pay))
        n = 180
    elif case == "dense":
        for i in range(140):
            pay = bytes(0xFF if rnd.random() < 0.55 else rnd.randrange(256)
                        for _ in range(rnd.randrange(0, 22)))
            parts.append(frame(i % 8, pay))
        n = 140
    elif case == "wide":
        for i in range(20):
            pay = bytes(rnd.randrange(256) for _ in range(1023))
            parts.append(frame(i % 8, pay))
        n = 20
    elif case == "mixed":
        for i in range(120):
            if i % 17 == 16:
                parts.append(empty_frame())
                continue
            pay = bytes(rnd.randrange(256) if rnd.random() < 0.6 else 0xFF
                        for _ in range(rnd.randrange(0, 64)))
            parts.append(frame(i % 8, pay))
            n += 1
    elif case == "long":
        for i in range(2600):
            pay = bytes(rnd.randrange(256) for _ in range(rnd.randrange(0, 9)))
            parts.append(frame(i % 8, pay))
        n = 2600
    elif case == "bulk":
        for i in range(1000):
            pay = bytes(rnd.randrange(256) for _ in range(1000))
            parts.append(frame(i % 8, pay))
        n = 1000
    else:
        raise ValueError(case)
    return b"".join(parts), n


def split(data, mode="whole", seed=7, k=2):
    """把字节串切片：whole / byte / pairs / ff（每个 FF 之后切一刀）/ random。"""
    n = len(data)
    if mode == "whole":
        return [data]
    if mode == "byte":
        return [data[i:i + 1] for i in range(n)] or [b""]
    if mode == "pairs":
        return [data[i:i + 2] for i in range(0, n, 2)] or [b""]
    if mode == "ff":
        out = []
        prev = 0
        for i, b in enumerate(data):
            if b == 0xFF:
                out.append(data[prev:i + 1])
                prev = i + 1
        out.append(data[prev:])
        return [x for x in out if x] or [b""]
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
