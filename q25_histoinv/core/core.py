
"""游程编码样本流的统计（现象：同一份流换个切法，等值相邻对、众数与直方图校验值就变）。

线格式见 cases.py 的模块说明：一条记录 = 样本值 0..15 + 无符号 LEB128 计数，
记录紧邻、没有分隔符；流尾没写完的记录是未完成记录，直接丢弃。
非法记录一律拒绝，且拒绝之后入口仍可继续处理后续合法输入：
样本值越界、计数为 0、计数字段超过两字节。

实现要点：逐字节状态机，状态跨 chunk 保持，任意切点结果一致；
只在记录级累加 16 个桶，绝不把游程展开成逐个样本，故常驻与流长度无关。
analyze 的全部累加量都是调用内局部变量，多线程之间没有共享可变状态；
模块级计数器 _STATS 的合并用锁保护。
"""

import struct
import threading
import zlib

_LIMIT = 16
_MASK = 0x7F
_CONT = 0x80

_STATS = {"bytes": 0, "samples": 0}
_STATS_LOCK = threading.Lock()


def reset_stats():
    with _STATS_LOCK:
        _STATS["bytes"] = 0
        _STATS["samples"] = 0


def stats():
    """返回本模块计数器：已消费字节数、已计入样本数。"""
    with _STATS_LOCK:
        return dict(_STATS)


def analyze(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    返回 {"n", "pairs", "sum", "mode", "hist_crc"}：样本数、等值相邻对数
    （跨记录与跨片段的相邻关系同样计入）、样本值之和、出现次数最多的样本值
    （并列取较小者，空流取 -1）、16 个桶计数按小端 u32 依次打包后的 crc32。
    """
    counts = [0] * _LIMIT
    n = 0
    pairs = 0
    total = 0
    prev = -1

    # 跨 chunk 保持的解析状态：
    # have   —— 是否已经读到记录头（样本值），正在吃计数字节
    # value  —— 当前记录的样本值
    # acc    —— LEB128 已累计的计数
    # shift  —— 下一个计数字节的位移（0 / 7；14 表示已出现两个续接字节）
    have = False
    value = 0
    acc = 0
    shift = 0
    consumed = 0

    for chunk in chunks:
        consumed += len(chunk)
        for b in chunk:
            if not have:
                # 记录头：样本值越界直接拒绝
                if b >= _LIMIT:
                    raise ValueError(1)
                value = b
                have = True
                shift = 0
                continue

            # 计数字节：LEB128 只允许 1..2 字节
            if shift == 0:
                acc = b & _MASK
            elif shift == 7:
                acc |= (b & _MASK) << 7
            else:
                # 第三个计数字节：计数字段超过两字节
                raise ValueError(2)

            if b & _CONT:
                shift += 7
                continue

            # 终止字节：计数为 0 的记录非法
            if not acc:
                raise ValueError(3)

            # 记录级累加，不展开样本：
            # 桶/总数/和直接加；游程内部贡献 acc-1 个等值相邻对，
            # 若上一记录同值，跨界再贡献 1 个（跨 chunk 同样成立）。
            counts[value] += acc
            n += acc
            total += value * acc
            pairs += acc - 1
            if prev == value:
                pairs += 1
            prev = value
            have = False

    # 流尾 have=True 即未完成记录，按规约直接丢弃。

    if n:
        mode = 0
        best = -1
        for v in range(_LIMIT):
            c = counts[v]
            if c > best:  # 严格大于：并列时保留较小的 v
                best = c
                mode = v
    else:
        mode = -1

    hist_crc = (
        zlib.crc32(struct.pack("<%dI" % _LIMIT, *counts)) & 0xFFFFFFFF
    )

    with _STATS_LOCK:
        _STATS["bytes"] += consumed
        _STATS["samples"] += n

    return {"n": n, "pairs": pairs, "sum": total, "mode": mode,
            "hist_crc": hist_crc}
