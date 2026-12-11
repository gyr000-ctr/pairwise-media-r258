
"""分片差异语料（按种子生成；验收侧另有未公开的畸形分片）。

一个分片是 (shard_id, [(offset, blob), ...])：
  shard_id 取 0..4095；同一分片内 offset 严格升序且互不重叠；
  offset 与 blob 长度之和不超过 4194304（4 MB 坐标空间，从 0 起算）；
  blob 非空，长度不超过 4096；一次调用的分片数不超过 4096。
"""
import random

OFF_MAX = 1 << 22
MAXSHARDS = 4096
MAXBLOB = 4096
PUBLIC = ("none", "single", "gapped", "adjacent", "overlap", "full",
          "replay", "ragged", "wide", "region", "bulk")


def shard(sid, items):
    return (sid, list(items))


def _blob(rnd, size):
    return bytes(rnd.randrange(256) for _ in range(size))


def shards(case="gapped", seed=7):
    """返回 (分片列表, 编辑条数)。"""
    rnd = random.Random(seed)
    if case == "none":
        return [], 0
    if case == "single":
        return [shard(0, [(0, b"\x01\x02"), (16, b"\x03")])], 2
    if case == "gapped":
        out = []
        pos = 0
        for k in range(40):
            pos += 8 + rnd.randrange(24)
            out.append(shard(k, [(pos, _blob(rnd, 1 + rnd.randrange(12)))]))
            pos += 40
        return out, 40
    if case == "adjacent":
        out = []
        pos = 64
        items = []
        for k in range(30):
            size = 1 + rnd.randrange(8)
            items.append((pos, _blob(rnd, size)))
            pos += size
        out.append(shard(0, items))
        out.append(shard(1, [(items[5][0], b"\xaa\xbb"), (items[12][0] + 1, b"\xcc")]))
        return out, 32
    if case == "overlap":
        out = []
        for k in range(12):
            items = []
            base = k * 7
            for j in range(9):
                items.append((base + j * 6, _blob(rnd, 5)))
            out.append(shard(k, items))
        return out, 108
    if case == "full":
        region = _blob(rnd, 512)
        out = [shard(9, [(0, region)])]
        for k in range(8):
            out.append(shard(k, [(k * 13, _blob(rnd, 7)), (300 + k * 20, _blob(rnd, 11))]))
        return out, 17
    if case == "replay":
        out = []
        for k in range(24):
            out.append(shard(k, [(k * 5, _blob(rnd, 3 + k % 5))]))
        return out + list(out), 48
    if case == "ragged":
        out = []
        pos = 0
        for k, size in enumerate((1, 2, 3, 7, 64, 4096, 1, 4095)):
            out.append(shard(k, [(pos, _blob(rnd, size))]))
            pos += size + 1
        return out, 8
    if case == "wide":
        out = []
        for k in range(16):
            items = [(k * 4096 + j * 6, _blob(rnd, 4)) for j in range(64)]
            out.append(shard(k, items))
        return out, 16 * 64
    if case == "region":
        out = []
        step = OFF_MAX // 4200
        for k in range(4096):
            off = k * step
            out.append(shard(k, [(off, bytes([k & 0xFF]) * 16)]))
        return out, 4096
    if case == "bulk":
        out = []
        pos = 0
        for k in range(512):
            out.append(shard(k, [(pos, _blob(rnd, 512))]))
            pos += 512
        return out, 512
    raise ValueError(case)
