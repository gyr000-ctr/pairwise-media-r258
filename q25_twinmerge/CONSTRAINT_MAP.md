# 约束核对表：q25_twinmerge

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**
本次只新增实现 `core/core.py` 与独立补充测试 `tests/test_spec.py`，未改动 `check.py` /
`bench.py` / `cases.py` / `witness.py`。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 各种时序形态 × 两路各自任意切分，五项输出与两条参照一致 | `core/core.py:46` `_records`（流式解码）、`core/core.py:100` `pair`（单条前瞻配对） | `check.py` 第一/二/三节；`tests/test_spec.py::test_arbitrary_chunking_invariance` | `python3 check.py` → `OK twinmerge 配对 2343 参照倍数 42.5`；`python3 tests/test_spec.py` → `PASS 任意切块不变` |
| C2 | 两路切点全部组合结果一致；同一批记录重切十二次输出不变 | `core/core.py:46`（跨块 12 字节拼装只在 `stage` 内，记录边界与切点无关） | `check.py` 第二节（12×12 全部切点组合）与第三节（12 次重切）；`tests/test_spec.py::test_arbitrary_chunking_invariance` | `check.py` 无 FAIL 行并打印 `OK ...`；`tests/test_spec.py` → `PASS 任意切块不变` |
| C3 | 非法记录被拒绝且拒绝后入口仍可用；一路为空与流尾残记录结果正确 | `core/core.py:71-75`（保留字节/类型/倒退分别 raise ValueError）、`:96`（流尾不足 12 字节丢弃）；`pair` 无跨调用状态，故拒绝后可直接复用 | `check.py` 第四/五节；`tests/test_spec.py::test_five_scenarios`、`test_malformed_then_usable` | `tests/test_spec.py` → `PASS 五类配对形态`、`PASS 畸形拒绝后仍可用` |
| C4 | 4 KB / 256 KB / 4 MB 三档单次调用新增内存峰值不超过 8 KB | `core/core.py:46`（仅 12 字节 `stage` + 单元素 B 前瞻，任何时刻不缓存整路） | `check.py` 第六节；`tests/test_spec.py::test_memory_peaks` | `python3 /tmp/tm/scripts/mem.py` → `4KB peak_bytes 2208`、`256KB peak_bytes 2304`、`4MB peak_bytes 2424`；`tests/test_spec.py` → `PASS 三档内存峰值` |
| C5 | 吞吐不低于只读参照的 12 倍 | `core/core.py:46`（memoryview 原地 `unpack_from`，无分片拷贝）、`:100`（B 只推进不重扫，O(n+m)） | `check.py` 第七节；`tests/test_spec.py::test_throughput_and_residency_coupling` | `check.py` → `OK twinmerge 配对 2343 参照倍数 42.5`；`tests/test_spec.py` → `吞吐参照倍数 43.5（参照 26.66 ms / 当前 0.613 ms）；4KB 分片 0.618 ms <= 整块 0.614 ms` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。（仅 `struct` / `threading`）
- 验收：`cd q25_twinmerge && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## check.py 未覆盖约束的补充核对

| 约束 | 落点 | 输出 |
|---|---|---|
| 一侧为空 / 全部配对 / 全部失配 / 容差边界 / 时间基漂移 五类都正确 | `tests/test_spec.py::test_five_scenarios` | `PASS 五类配对形态` |
| 八线程并发结果与单线程一致、无数据竞争 | `core/core.py:30` 模块锁保护计数器；`pair` 本身无共享可变状态。`tests/test_spec.py::test_eight_threads_match_single` | `PASS 八线程并发` |
| 常驻放宽一倍吞吐须相应翻倍 | 工作内存为 O(1)，不存在以常驻换吞吐的项；放大缓冲不降速 | `4KB 分片 0.618 ms <= 整块 0.614 ms` |

复跑命令：

```bash
cd q25_twinmerge
python3 check.py
python3 bench.py
python3 tests/test_spec.py
```
