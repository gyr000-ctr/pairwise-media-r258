
"""定界符帧流的流式统计（现象：同一份流换个切法，帧数、校验和与通道计数就变）。

线格式与长度上限见 cases.py 的模块说明：帧体 + 两字节定界符，帧体内的定界符字节
写成「该字节 + 00」；解码后首字节是通道号 0..7；两个定界符紧邻的空帧不参与统计。
非法输入一律拒绝，且拒绝之后入口仍可继续处理后续合法输入：
通道号越界、解码后帧体超过 1024、定界符字节后紧跟 00/定界符以外的字节。
末尾没有闭合定界符的残字节是未完成帧，直接丢弃，不算非法。
"""

_STATS = {"bytes": 0, "frames": 0, "staging": 0}


def reset_stats():
    _STATS["bytes"] = 0
    _STATS["frames"] = 0
    _STATS["staging"] = 0


def stats():
    """返回本模块计数器：已消费字节数、已提交帧数、解码暂存峰值字节数。"""
    return dict(_STATS)


def analyze(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    返回 {"frames", "bytes", "crc_xor", "by_kind", "max_len"}：已提交帧数、
    解码帧体总字节数（含通道号）、各帧 crc32 的异或、八个通道各自的帧数、
    最长解码帧体字节数。
    """
    raise NotImplementedError
