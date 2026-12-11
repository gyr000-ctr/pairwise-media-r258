
"""分片差异合并（现象：分片乱序到达或整段重放后，覆盖字节数与合并校验值就变）。

分片格式见 cases.py 的模块说明。合并规则：把所有编辑按 (offset, shard_id, 片内序号)
从小到大排开，同一字节位置由排在最前的那条编辑决定；读取位置连续的一段算一个连续段。
同一 shard_id 再次出现时整份跳过（重复计数），不计入合并。
非法输入一律拒绝，且拒绝之后入口仍可继续处理后续合法输入：
shard_id 越界、blob 为空、编辑越出坐标空间、同一分片内 offset 未严格升序、分片数超限。
"""

_STATS = {"calls": 0, "edits": 0}


def reset_stats():
    _STATS["calls"] = 0
    _STATS["edits"] = 0


def stats():
    """返回本模块计数器：调用次数、已计入的编辑条数。"""
    return dict(_STATS)


def merge(shards):
    """shards: 分片序列，每项为 (shard_id, [(offset, blob), ...])。

    返回 {"applied", "shadowed", "runs", "covered", "digest", "skipped"}：
    贡献过字节的编辑条数、被更高优先级编辑遮住的字节数、连续段数、
    覆盖字节总数、各连续段 crc32 的异或、被跳过的重复分片数。
    """
    raise NotImplementedError
