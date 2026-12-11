"""分片差异合并（现象：分片乱序到达或整段重放后，覆盖字节数与合并校验值就变）。

分片格式见 cases.py 的模块说明。合并规则：把所有编辑按 (offset, shard_id, 片内序号)
从小到大排开，同一字节位置由排在最前的那条编辑决定；读取位置连续的一段算一个连续段。
同一 shard_id 再次出现时整份跳过（重复计数），不计入合并。
非法输入一律拒绝，且拒绝之后入口仍可继续处理后续合法输入：
shard_id 越界、blob 为空、编辑越出坐标空间、同一分片内 offset 未严格升序、分片数超限。

实现要点
--------
* 先按输入校验并去重（重复 shard_id 整份跳过），再把每条编辑压成
  ``(offset << 12 | shard_id, blob)`` 这个唯一的排序键 —— 分片内 offset 严格升序、
  分片 id 唯一，因此同一 offset 不会出现同 id 的两条编辑，键即全序，排序按
  字节位置优先级进行。
* 覆盖与校验值按 32 KB 的地址窗口扫描：每个窗口只保留一个 32 KB 的内容缓冲，
  逐条把编辑的未覆盖片段用切片整体写入（C 层速度），再用窗口内合并后的覆盖
  区间增量累计 crc32。内存与地址空间大小无关，只与窗口大小和编辑条数有关。
* 所有输出（覆盖合计、遮蔽字节、连续段数、段校验异或）都由区间并集精确导出，
  与逐字节涂色参照逐项相同，因此到达顺序、整段重放都不影响结果。
"""

import zlib
from bisect import bisect_left
from operator import itemgetter
from threading import Lock

_STATS = {"calls": 0, "edits": 0}
_STATS_LOCK = Lock()

OFF_MAX = 1 << 22          # 4 MB 坐标空间
MAX_SHARDS = 4096
MAX_BLOB = 4096            # 单条 blob 上限
_SHIFT = 12                # shard_id 占 12 位，拼进排序键
_WIN = 1 << 15             # 32 KB 扫描窗口

_KEY = itemgetter(0)       # 排序键 / 二分键
_IV0 = itemgetter(0)       # 区间起点


def reset_stats():
    _STATS["calls"] = 0
    _STATS["edits"] = 0


def stats():
    """返回本模块计数器：调用次数、已计入的编辑条数。"""
    return dict(_STATS)


def _bad(msg):
    raise ValueError(msg)


def merge(shards):
    """shards: 分片序列，每项为 (shard_id, [(offset, blob), ...])。

    返回 {"applied", "shadowed", "runs", "covered", "digest", "skipped"}：
    贡献过字节的编辑条数、被更高优先级编辑遮住的字节数、连续段数、
    覆盖字节总数、各连续段 crc32 的异或、被跳过的重复分片数。
    """
    with _STATS_LOCK:
        _STATS["calls"] += 1

    try:
        n = len(shards)
    except TypeError:
        # 非定长可迭代：最多取上限+1 项即可判定超限，避免无界展开。
        seq = []
        try:
            it = iter(shards)
        except TypeError:
            _bad("分片集合必须是可迭代序列")
        for entry in it:
            seq.append(entry)
            if len(seq) > MAX_SHARDS:
                _bad("分片数超过上限 %d" % MAX_SHARDS)
        shards = seq
        n = len(seq)
    if n > MAX_SHARDS:
        _bad("分片数 %d 超过上限 %d" % (n, MAX_SHARDS))

    edits = []             # (packed_key, blob)
    seen = 0               # shard_id 位图（4096 位 ≈ 0.5 KB，省去集合开销）
    skipped = 0
    total_bytes = 0

    for entry in shards:
        try:
            sid, items = entry
        except (TypeError, ValueError):
            _bad("分片项必须是 (shard_id, items)")
        if not isinstance(sid, int) or sid < 0 or sid >= MAX_SHARDS:
            _bad("shard_id 越界: %r" % (sid,))
        bit = 1 << sid
        if seen & bit:
            # 整段重放：整份跳过，不再校验其内容
            skipped += 1
            continue
        seen |= bit
        if isinstance(items, (str, bytes, bytearray)):
            _bad("分片 %d 的 items 不是编辑序列" % sid)
        try:
            it = iter(items)
        except TypeError:
            _bad("分片 %d 的 items 不可迭代" % sid)
        prev_off = -1
        prev_end = 0
        for item in it:
            try:
                off, blob = item
            except (TypeError, ValueError):
                _bad("编辑项必须是 (offset, blob)")
            if not isinstance(off, int) or off < 0:
                _bad("编辑 offset 非法: %r" % (off,))
            if not isinstance(blob, (bytes, bytearray)):
                _bad("编辑内容必须是 bytes/bytearray")
            ln = len(blob)
            if ln == 0:
                _bad("分片 %d 含空内容编辑" % sid)
            if ln > MAX_BLOB or off + ln > OFF_MAX:
                _bad("分片 %d 的编辑越出坐标空间" % sid)
            if off <= prev_off or off < prev_end:
                _bad("分片 %d 内 offset 未严格升序或互相重叠" % sid)
            prev_off = off
            prev_end = off + ln
            total_bytes += ln
            edits.append((off << _SHIFT | sid, blob))

    if not edits:
        return {"applied": 0, "shadowed": 0, "runs": 0, "covered": 0,
                "digest": 0, "skipped": skipped}

    # 键唯一：排序时不会比较 blob。
    edits.sort()

    end_max = 0
    for key, blob in edits:
        e = (key >> _SHIFT) + len(blob)
        if e > end_max:
            end_max = e

    n_edits = len(edits)
    flags = bytearray(n_edits)      # 每条编辑是否贡献过字节
    buf = bytearray(_WIN)           # 唯一的窗口内容缓冲
    covered = 0
    applied = 0
    runs = 0
    digest = 0
    crc = 0
    open_run = False
    win = _WIN
    shift = _SHIFT
    last = end_max - 1

    w0 = 0
    while w0 <= last:
        w1 = w0 + win

        # 能触及本窗口的编辑：off + MAX_BLOB > w0 且 off < w1。blob 长度不超过
        # MAX_BLOB，因此只需从 off >= w0 - MAX_BLOB 处开始二分。
        lb = w0 - MAX_BLOB
        if lb < 0:
            lb = 0
        t = bisect_left(edits, lb << shift, key=_KEY)
        intervals = []              # 窗口内已覆盖区间的并集（互不相交）
        while t < n_edits:
            key, blob = edits[t]
            off = key >> shift
            if off >= w1:
                break
            ln = len(blob)
            if off + ln <= w0:
                t += 1
                continue
            s = off - w0
            if s < 0:
                s = 0
            e = off + ln - w0
            if e > win:
                e = win
            if e <= s:
                t += 1
                continue

            # 相对现有覆盖并集求未覆盖片段，切片整体写入。
            i = bisect_left(intervals, s, key=_IV0)
            if i and intervals[i - 1][1] >= s:
                i -= 1
            cur = s
            hit = False
            j = i
            li = len(intervals)
            while j < li and intervals[j][0] < e:
                a, b = intervals[j]
                if b <= cur:
                    j += 1
                    continue
                if a > cur:
                    gs, ge = cur, a
                    bo = gs + w0 - off
                    buf[gs:ge] = blob[bo:bo + (ge - gs)]
                    covered += ge - gs
                    hit = True
                    cur = a
                if b > cur:
                    cur = b
                if cur >= e:
                    break
                j += 1
            if cur < e:
                gs, ge = cur, e
                bo = gs + w0 - off
                buf[gs:ge] = blob[bo:bo + (ge - gs)]
                covered += ge - gs
                hit = True

            if hit and not flags[t]:
                flags[t] = 1
                applied += 1

            # 把 [s, e) 并入覆盖并集（与相邻/重叠区间合并）。
            i = bisect_left(intervals, s, key=_IV0)
            if i and intervals[i - 1][1] >= s:
                i -= 1
            j = i
            while j < li and intervals[j][0] <= e:
                j += 1
            ns, ne = s, e
            if i < j:
                if intervals[i][0] < ns:
                    ns = intervals[i][0]
                if intervals[j - 1][1] > ne:
                    ne = intervals[j - 1][1]
            intervals[i:j] = [(ns, ne)]
            t += 1

        # 从窗口覆盖并集上增量累计连续段与 crc32。
        for a, b in intervals:
            if open_run and a == 0:
                crc = zlib.crc32(memoryview(buf)[a:b], crc)
            else:
                if open_run:
                    digest ^= crc
                crc = zlib.crc32(memoryview(buf)[a:b], 0)
                runs += 1
                open_run = True
            if b != win:
                digest ^= crc
                open_run = False
        if open_run and not intervals:
            # 上一窗口末字节覆盖、本窗口整段无覆盖：连续段在此断开。
            digest ^= crc
            open_run = False

        w0 = w1

    if open_run:
        digest ^= crc

    with _STATS_LOCK:
        _STATS["edits"] += n_edits

    return {"applied": applied, "shadowed": total_bytes - covered, "runs": runs,
            "covered": covered, "digest": digest & 0xFFFFFFFF, "skipped": skipped}
