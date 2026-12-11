
"""游程编码样本流的统计（现象：同一份流换个切法，等值相邻对、众数与直方图校验值就变）。

线格式见 cases.py 的模块说明：一条记录 = 样本值 0..15 + 无符号 LEB128 计数，
记录紧邻、没有分隔符；流尾没写完的记录是未完成记录，直接丢弃。
非法记录一律拒绝，且拒绝之后入口仍可继续处理后续合法输入：
样本值越界、计数为 0、计数字段超过两字节。
"""

_STATS = {"bytes": 0, "samples": 0}


def reset_stats():
    _STATS["bytes"] = 0
    _STATS["samples"] = 0


def stats():
    """返回本模块计数器：已消费字节数、已计入样本数。"""
    return dict(_STATS)


def analyze(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    返回 {"n", "pairs", "sum", "mode", "hist_crc"}：样本数、等值相邻对数
    （跨记录与跨片段的相邻关系同样计入）、样本值之和、出现次数最多的样本值
    （并列取较小者，空流取 -1）、16 个桶计数按小端 u32 依次打包后的 crc32。
    """
    raise NotImplementedError
