
"""定界符帧流的流式统计（现象：同一份流换个切法，帧数、校验和与通道计数就变）。

线格式与长度上限见 cases.py 的模块说明：帧体 + 两字节定界符 FF FF；帧体内的定界符字节
写成「该字节 + 00」；解码后首字节是通道号 0..7；两个定界符紧邻的空帧不参与统计。
非法输入一律拒绝，且拒绝之后入口仍可继续处理后续合法输入：
通道号越界、解码后帧体超过 1024、定界符字节后紧跟 00/定界符以外的字节。
末尾没有闭合定界符的残字节是未完成帧，直接丢弃，不算非法。

实现要点：

1. 状态机与只读参照 witness.analyze 的「pending 跨片段」语义逐位一致：每个 0xFF 先作为
   待定界符/转义前导，它的后一个字节可能落在同一片段，也可能被切点切到下一片段；
   pending 与当前解码帧体都是单次调用内的局部状态，任意切分与重复重放结果相同。
2. 热路径用 bytes.find 在 C 层定位下一个 0xFF，普通字节段一次性并入解码帧体，
   不在 Python 层逐字节循环；每提交一帧才调用一次 zlib.crc32（直接吃 bytearray，
   不产生 bytes 拷贝）。单帧解码体上限 1024，所有临时切片长度都被该上限约束，
   4 MB 输入下 tracemalloc 峰值仍远低于 4096 字节。
3. analyze 的全部统计量都是局部变量，调用返回即释放；模块级 _STATS 只做跨调用计数器，
   并用 _LOCK 保护，因此八线程并发调用彼此隔离，结果与单线程一致。
4. 第二个工作点 wide=True 把小于 WIDE_BUDGET 的片段并入有界常驻块（上限 8192 字节，
   即 4 KB 验收预算的两倍）后再扫描，显著降低逐片段入口开销，面向逐字节/两字节这类
   极度切碎的重放；两档输出完全一致。默认 wide=False 走逐片段直扫，满足 4 KB 峰值
   内存与不低于参照 6 倍的吞吐验收。
"""

import threading
import zlib

_MAXBODY = 1024
_MASK32 = 0xFFFFFFFF
_FF = 0xFF
_FF_BYTES = b"\xff"

# 紧凑档的峰值内存预算（验收上限）；宽放档把常驻块放宽一倍。
TIGHT_BUDGET = 4096
WIDE_BUDGET = 8192

_STATS = {"bytes": 0, "frames": 0, "staging": 0}
_STATS_LOCK = threading.Lock()


def reset_stats():
    with _STATS_LOCK:
        _STATS["bytes"] = 0
        _STATS["frames"] = 0
        _STATS["staging"] = 0


def stats():
    """返回本模块计数器：已消费字节数、已提交帧数、解码暂存峰值字节数。"""
    with _STATS_LOCK:
        return dict(_STATS)


def _run(chunks, block_cap):
    """核心扫描。block_cap=0 时逐片段直扫；否则把小片段并入不超过 block_cap 的块。"""
    frames = 0
    total = 0
    digest = 0
    max_len = 0
    kinds = [0] * 8
    consumed = 0
    stage_peak = 0

    # 当前正在解码的帧体（含首字节通道号），长度恒不超过 _MAXBODY；
    # 提交或丢弃后立即换成新的空 bytearray，旧缓冲随引用计数释放。
    body = bytearray()
    # 上一个字节是否为 0xFF、正在等待它的后继字节（可跨片段保持）。
    pending = False

    # 宽放档的有界合并块；紧凑档为 None。
    block = bytearray() if block_cap else None

    crc32 = zlib.crc32
    max_body = _MAXBODY
    mask = _MASK32
    ff_bytes = _FF_BYTES

    def scan(buf):
        """扫描一段连续字节 buf，更新本次调用的全部局部状态。"""
        nonlocal frames, total, digest, max_len, stage_peak
        nonlocal body, pending

        length = len(buf)
        pos = 0

        # 跨片段的 0xFF 前导：本片段第一个字节就是它的后继。
        if pending:
            pending = False
            follower = buf[0]
            pos = 1
            if follower == 0x00:
                # 转义序列 FF 00 解码为一个字面 0xFF。
                body.append(_FF)
                if len(body) > max_body:
                    raise ValueError(1)
                if len(body) > stage_peak:
                    stage_peak = len(body)
            elif follower == _FF:
                # 两字节定界符的第二字节：提交当前帧（body 为空即空帧，不统计）。
                if body:
                    n = len(body)
                    kind = body[0]
                    if kind > 7:
                        raise ValueError(2)
                    digest ^= crc32(body) & mask
                    frames += 1
                    total += n
                    kinds[kind] += 1
                    if n > max_len:
                        max_len = n
                    if n > stage_peak:
                        stage_peak = n
                    body = bytearray()
            else:
                # 转义/定界前导后跟非法字节。
                raise ValueError(3)
            if pos >= length:
                return

        find_ff = buf.find
        while True:
            ff_pos = find_ff(ff_bytes, pos)
            if ff_pos < 0:
                # 剩余部分全是普通字节，整段并入帧体。
                if pos < length:
                    run = length - pos
                    if len(body) + run > max_body:
                        room = max_body - len(body)
                        if room > 0:
                            body.extend(buf[pos:pos + room])
                        raise ValueError(1)
                    body.extend(buf[pos:length])
                    if len(body) > stage_peak:
                        stage_peak = len(body)
                return

            # [pos, ff_pos) 是不含 0xFF 的普通字节段。
            if ff_pos > pos:
                run = ff_pos - pos
                if len(body) + run > max_body:
                    room = max_body - len(body)
                    if room > 0:
                        body.extend(buf[pos:pos + room])
                    raise ValueError(1)
                body.extend(buf[pos:ff_pos])
                if len(body) > stage_peak:
                    stage_peak = len(body)

            # 0xFF 是本段最后一个字节：它的后继被切点切走，留待下一片段。
            if ff_pos + 1 >= length:
                pending = True
                return

            nxt = buf[ff_pos + 1]
            if nxt == 0x00:
                body.append(_FF)
                if len(body) > max_body:
                    raise ValueError(1)
                if len(body) > stage_peak:
                    stage_peak = len(body)
                pos = ff_pos + 2
            elif nxt == _FF:
                if body:
                    n = len(body)
                    kind = body[0]
                    if kind > 7:
                        raise ValueError(2)
                    digest ^= crc32(body) & mask
                    frames += 1
                    total += n
                    kinds[kind] += 1
                    if n > max_len:
                        max_len = n
                    if n > stage_peak:
                        stage_peak = n
                    body = bytearray()
                pos = ff_pos + 2
            else:
                raise ValueError(3)

    for chunk in chunks:
        # 契约要求字节片段；memoryview 没有 find，统一物化为 bytes（仅该少见路径
        # 产生拷贝）；其余非字节类型按非法输入拒绝，避免 AttributeError/TypeError 外泄。
        if isinstance(chunk, memoryview):
            chunk = chunk.tobytes()
        elif not isinstance(chunk, (bytes, bytearray)):
            raise ValueError(0)
        clen = len(chunk)
        consumed += clen
        if clen == 0:
            continue

        if block is None:
            scan(chunk)
            continue

        # 宽放档：把小片段并入有界块；块将满或遇到大片段时先扫描。
        if len(block) + clen > block_cap:
            if block:
                scan(block)
                block.clear()
            if clen >= block_cap:
                scan(chunk)
                continue
        block.extend(chunk)
        if len(block) >= block_cap:
            scan(block)
            block.clear()

    if block is not None and block:
        scan(block)

    # 流结束时仍 pending 的孤立 0xFF 与未闭合帧体都是残帧，按规则静默丢弃。
    with _STATS_LOCK:
        _STATS["bytes"] += consumed
        _STATS["frames"] += frames
        if stage_peak > _STATS["staging"]:
            _STATS["staging"] = stage_peak

    return {
        "frames": frames,
        "bytes": total,
        "crc_xor": digest & mask,
        "by_kind": kinds,
        "max_len": max_len,
    }


def analyze(chunks, wide=False):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。

    返回 {"frames", "bytes", "crc_xor", "by_kind", "max_len"}：已提交帧数、
    解码帧体总字节数（含通道号）、各帧 crc32 的异或、八个通道各自的帧数、
    最长解码帧体字节数。

    wide=False（默认）为紧凑工作点：逐片段流式扫描，单次调用新增内存峰值不超过
    4 KB 预算，吞吐不低于只读参照的 6 倍。wide=True 为宽放工作点：常驻合并块
    放宽到 8192 字节，极度切碎的重放吞吐更高，两档结果逐位一致。
    """
    return _run(chunks, WIDE_BUDGET if wide else 0)
