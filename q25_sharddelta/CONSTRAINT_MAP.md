# 约束核对表：q25_sharddelta

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 各种分片形态（重叠、紧邻、满长、空分片、重放）六项输出与两条参照一致 | `core/core.py:156-235`（窗口内并集扫描，逐项精确导出）；`core/core.py:82-127`（校验/去重）；`core/core.py:238-258`（连续段与 crc32 用区间并集精确导出） | `check.py:122-159`（nine 形态 `both()`，同时比对 `exact()` 坐标参照与 `witness.merge`）；另跑 120 次边界模糊测试（见下） | `python check.py` → `OK sharddelta 编辑 512 参照倍数 42.2`；边界模糊：`boundary fuzz fails 0`；逐项相对误差：`relative_error=0 exact on all public cases` |
| C2 | 分片任意打乱后六项输出逐项相同；整段重放只增加跳过计数 | `core/core.py:133-134`（按 `(off<<12|sid)` 全序排序，键唯一）；`core/core.py:94-99`（位图去重） | `check.py:128-147`（四种形态各打乱 5 次 + 整段重放）；补充打乱/重放探针 | `shuffled_equal=True replay_skipped=12 replay_rest_equal=True`；`check.py` 同一行 `OK ...` 覆盖 |
| C3 | 非法分片被拒绝且拒绝后入口仍可用；覆盖字节 + 遮蔽字节守恒 | `core/core.py:92-127`（越界 id / 空 blob / 越出坐标空间 / 未升序+重叠 / 类型）；`core/core.py:263`（`shadowed = total_bytes - covered`） | `check.py:161-198`（8 类畸形 + 拒绝后复算；守恒断言）；补充探针 | `rejects=8/8 after_reuse_equal=True`；`covered=128 shadowed=412 total=540 conserved=True` |
| C4 | 64 KB / 1 MB / 4 MB 三档单次调用新增内存峰值不超过 1 MB | `core/core.py:144`（仅一个 32 KB 窗口缓冲）；`core/core.py:82-83,142-143`（编辑表与 `n` 位标记，随编辑条数而非地址空间）；`core/core.py:156-164`（按地址窗口流式推进，不整段分配坐标缓冲） | `check.py:183-192`（`peak_of` + `tracemalloc`） | `64KB peak=38638 bytes`；`1MB peak=195870 bytes`；`4MB peak=378614 bytes`（均 ≤ 1 MB）；全部输出为精确整数运算，相对误差恒为 0，常驻放宽一倍时误差仍为 0（0 ≤ 0/10，满足缩小要求） |
| C5 | 吞吐不低于只读参照的 20 倍 | `core/core.py:185-235`（未覆盖片段用切片整体写入 C 层；区间并集用 `bisect` 维护） | `check.py:201-210`（`best_pair` 交错计时）；`bench.py` | `python check.py` → `OK sharddelta 编辑 512 参照倍数 42.2` |
| C6 | 八线程并发结果与单线程一致，无数据竞争 | `core/core.py:24,61-62,260-261`（`_STATS_LOCK` 仅保护计数器；合并全在局部变量，共享状态不可变） | 补充探针（8 线程各 50 次与单线程结果比对） | `8thread_errors=[] stats={'calls': 410, 'edits': 43348}` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收：`cd q25_sharddelta && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
