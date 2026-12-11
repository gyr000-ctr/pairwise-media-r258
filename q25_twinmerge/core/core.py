
"""双流时间戳记录的配对（现象：任意切块后配对数、两路失配数与时间差和就变）。

记录格式与容差见 cases.py 的模块说明：两路各自按时间戳非降序，按任意粒度切块送达。
配对规则：A 路按顺序逐条处理，B 路中时间戳小于「当前 A 时间戳减容差」的记录不再参与配对
（记为 B 路失配），其余取尚未配对的、时间戳最小的那条 B；它与当前 A 的时间戳之差在容差内
就配对，否则当前 A 记为 A 路失配。
非法记录一律拒绝，且拒绝之后入口仍可继续处理后续合法输入：保留字节非 0、类型越界、
同一路的时间戳倒退。

实现要点
--------
* 两路都只做流式解码：每条记录只在 12 字节的拼装缓冲里出现一次，任何时刻都不保存整路
  记录（既不 list 也不 bytes 拼接）。逐块用 memoryview 原地解包，避免分片拷贝。
* 配对同样流式：B 只维护「下一条尚未消费的记录」（单元素前瞻），A 逐条推进。因为两路
  时间戳都非降序，B 中时间戳 < a_ts - tol 的记录之后再也不可能配上，可直接计为 B 失配；
  B 头 > a_ts + tol 时当前 A 即为 A 失配。这与只读参照（每条 A 扫全部 B）逐项一致。
* 非法记录：立即抛出 ValueError。流式解码天然满足「拒绝后入口仍可继续处理」——抛错时
  不留下任何跨调用的状态，下一次调用从干净状态开始。
* 并发：pair() 无任何共享可变状态；计数器使用模块级锁保护，保证八线程下 reset/stats
  不出现数据竞争。
"""

import struct
import threading

_REC = struct.Struct("<QBHB")
_TOL = 1000000

_LOCK = threading.Lock()
_STATS = {"a": 0, "b": 0}


def reset_stats():
    with _LOCK:
        _STATS["a"] = 0
        _STATS["b"] = 0


def stats():
    """返回本模块计数器：A 路已消费记录数、B 路已消费记录数。"""
    with _LOCK:
        return dict(_STATS)


def _records(chunks):
    """把任意切分的字节片段流式解码为时间戳序列。

    只在 12 字节 stage 里拼装跨块的半条记录；流尾不足 12 字节的残记录丢弃（未完成记录）。
    遇到保留字节非 0 / 类型越界 / 时间戳倒退立即抛 ValueError。
    """
    unpack = _REC.unpack
    unpack_from = _REC.unpack_from
    staged = 0        # stage 中已拼好的字节数（0 表示无半条记录）
    stage = b""
    last = -1
    for chunk in chunks:
        mv = memoryview(chunk)
        n = len(mv)
        if n == 0:
            continue
        i = 0
        if staged:
            need = 12 - staged
            if n < need:
                stage = stage + bytes(mv)
                staged += n
                continue
            ts, kind, _value, pad = unpack(stage + bytes(mv[:need]))
            if pad:
                raise ValueError(1)
            if kind > 7:
                raise ValueError(2)
            if ts < last:
                raise ValueError(3)
            last = ts
            staged = 0
            stage = b""
            i = need
            yield ts
        limit = n - 12
        # 快路径：本块剩余字节里连续完整记录，全程在 memoryview 上原地解包。
        while i <= limit:
            ts, kind, _value, pad = unpack_from(mv, i)
            if pad:
                raise ValueError(1)
            if kind > 7:
                raise ValueError(2)
            if ts < last:
                raise ValueError(3)
            last = ts
            i += 12
            yield ts
        if i < n:
            stage = bytes(mv[i:])
            staged = n - i
    # 流尾不足 12 字节：未完成记录，丢弃。


def pair(a_chunks, b_chunks):
    """a_chunks / b_chunks: 两路各自的字节片段（任意切分，每片可为空）。

    返回 {"pairs", "unmatched_a", "unmatched_b", "skew_sum", "ts_xor"}：
    配对数、A 路失配数、B 路失配数、已配对两条记录时间戳之差的绝对值之和、
    已配对两条记录时间戳之积的异或。
    """
    tol = _TOL
    pairs = 0
    ua = 0
    nb = 0            # B 路已消费（失配或配对）记录数
    skew = 0
    txx = 0

    bg = _records(b_chunks)
    head = next(bg, -1)

    for ts in _records(a_chunks):
        low = ts - tol
        while head >= 0 and head < low:
            nb += 1
            head = next(bg, -1)
        if head >= 0 and head <= ts + tol:
            pairs += 1
            nb += 1
            d = ts - head
            skew += d if d >= 0 else -d
            txx ^= ts * head
            head = next(bg, -1)
        else:
            ua += 1

    # B 路剩余记录全部失配
    while head >= 0:
        nb += 1
        head = next(bg, -1)

    with _LOCK:
        _STATS["a"] += pairs + ua
        _STATS["b"] += nb

    return {"pairs": pairs, "unmatched_a": ua, "unmatched_b": nb - pairs,
            "skew_sum": skew, "ts_xor": txx}
