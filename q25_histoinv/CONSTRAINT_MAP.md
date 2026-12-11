# 约束核对表：q25_histoinv

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 各种游程分布 × 不切/逐字节/两字节/随机切分，五项输出与两条参照一致 | `core/core.py:39` `analyze`；跨片段状态机 `core/core.py:57-102`；记录级累加 `core/core.py:95-101`；众数并列取小 `core/core.py:108-114`；hist_crc `core/core.py:117-118` | `check.py` main() 第一节（none/single/flat/ramp/noise/spiky/wide/edge × whole/byte/pairs/random，同时比对 `exact` 与 `witness`） | `python check.py` → `OK histoinv 样本 1048576 参照倍数 376.4`（退出码 0，任一不符即 `FAIL` 退出 1） |
| C2 | 短流枚举全部两个切点；同一批记录重切二十次五项输出不变 | 同 C1，解析状态（`have/value/acc/shift`）在 chunk 间保持、无缓冲拼接，故与切法无关 | `check.py` main() 第二、三节（edge/seed19 全部 (i,j) 双切点；noise/seed23 二十次随机重切） | 同一次 `python check.py` 全程无 `FAIL`，末行 `OK histoinv 样本 1048576 参照倍数 376.4`；另模糊测试 `python -I /tmp/histoinv_verify/fuzz.py` → `checked=11244 fails=0`（含 400 条随机合法流全切点/逐字节/随机切 core 对 witness 逐项比对） |
| C3 | 非法记录被拒绝且拒绝后入口仍可用；空流、单样本与流尾残记录结果正确 | 值越界 `core/core.py:69` `raise ValueError(1)`；计数超两字节 `core/core.py:82` `ValueError(2)`；计数为 0 `core/core.py:90` `ValueError(3)`；全部累加量为调用内局部变量（`core/core.py:46-58`），异常不污染后续调用；流尾半条记录随 `have=True` 丢弃（`core/core.py:104` 注释） | `check.py` main() 第四、五节（空流/空片段/4 种残记录整块与逐字节；6 类非法记录整块与逐字节必须抛 ValueError，随后“拒绝后复算/复算2”）；fuzz 第 3 节 2000 条 0..30 字节随机畸形串，core 与 witness 的抛错/接受行为逐条一致 | `python check.py` 通过第五节无 `非法记录未被拒绝`；fuzz 输出 `checked=11244 fails=0`（含 `4MB peak traced alloc: 981 bytes (limit 65536)`） |
| C4 | 4 KB / 256 KB / 4 MB 三档单次调用新增内存峰值不超过 64 KB | 不物化样本列表、不拼接流：仅 16 元素 `counts` 与标量状态（`core/core.py:46-58`），常驻与流长度无关 | `check.py` main() 第六节 `peak_of(tracemalloc)` 三档断言 `peak > MEM_MAX(65536)` 即 FAIL，并核对已消费字节与自报样本数 | `python check.py` 通过第六节；独立实测 4 MB 流：`4MB peak traced alloc: 981 bytes (limit 65536), result n=2097152` |
| C5 | 吞吐不低于只读参照的 20 倍 | 记录级算术累加替代 witness 的 `vals.extend([v]*c)` 展开与多遍扫描（witness 字节码反汇编可见），每条记录 O(1) | `check.py` main() 第七节 `best_pair` 交错计时比对 `witness.analyze`，`ratio < 20.0` 即 FAIL；`bench.py` 打印 bulk 速率 | `python check.py` → `OK histoinv 样本 1048576 参照倍数 376.4`；`bench.py` 末行 `bulk bytes=1536 samples=1048576 samples_per_s=14968763978` |
| C6 | 单样本、全部等值、长游程、多桶混合、空码流五类都要正确统计 | 同 C1；长游程 acc 最大 16383 且桶为 Python 整数无溢出；空流 mode=-1、全零直方图 crc 由同一打包路径给出（`core/core.py:106-118`） | `check.py` 第一节的 single/flat/wide/noise/none 五案；fuzz 第 2 节五类形态整块/逐字节/两两字节/随机切，第 9 节众数并列取小者 | `check.py` bench 段原始行：`case=none ... mode=-1 ...`、`case=single ... samples=1 ...`、`case=flat ... mode=9 ...`、`case=wide ... samples=569760 ...`、`case=noise ... mode=3 ...`；fuzz `checked=11244 fails=0` |
| C7 | 八线程并发结果与单线程一致，无数据竞争 | `analyze` 无可变共享状态，所有累加量均为函数局部变量；模块级 `_STATS` 合并经 `_STATS_LOCK` 保护（`core/core.py:21-36, 120-122`），仅标准库 `threading` | fuzz 第 6 节：10 案 × 3 种切分共 30 组任务分 8 线程各重复 50 次，结果逐次对 witness；第 7 节 8 线程各 200 次 bulk 调用，模块计数器总量精确 | fuzz 输出 `checked=11244 fails=0`（线程段无 `THREAD ERRORS`、统计段无 `STATS MISMATCH`） |
| C8 | 只允许标准库；畸形输入不崩溃/不越界且之后可继续处理 | `core/core.py:16-18` 仅 import `struct/threading/zlib`，全部标准库；所有畸形在字节进入算术前以 ValueError 拒绝，无任何下标越界路径（值先验 `<16` 才索引 `counts`） | fuzz 第 3 节 2000 条全随机字节（含 0x00、0xFF、孤立续接字节等）整块/逐字节/中途切三种喂法；C3 的 6 类固定畸形 | `checked=11244 fails=0`；进程正常退出，无异常逃逸出 ValueError 之外的类型 |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收：`cd q25_histoinv && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
- 外部强化验证脚本位于仓库外 `/tmp/histoinv_verify/fuzz.py`（独立目录、`python -I` 运行），
  不修改仓库内任何检查/语料/参照文件；`git status` 仅 `core/core.py` 一处源码改动。
