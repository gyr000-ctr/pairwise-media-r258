# 约束核对表：q25_bitplanexor

每条约束都能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**未改动 `tests/spec.rs` 与 `Cargo.toml`（仅实现 `src/lib.rs`，新增本核对表与
`.gitignore`）；只使用 Rust 标准库，`[dependencies]` 为空，全程 `--offline`。**

验收命令（README 约定）：

```bash
cd q25_bitplanexor && cargo test --release --offline -q   # 8 passed; 0 failed
cd q25_bitplanexor && cargo run --release --offline --bin bench
```

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 任意切分下逐项给出 8 个平面摘要、总置位数、校验值，与仓库只读参照 `slow`（`tests/spec.rs:22`）逐项一致 | `plane_xor` `src/lib.rs:106`；8×8 转置 `transpose8` `src/lib.rs:55`；组发射/摘要累积 `emit_group` `src/lib.rs:70`；checksum `src/lib.rs:220` | `bitplanes_match_bit_by_bit_reference` `tests/spec.rs:66`；`bitplane_layout_is_lsb_first` `tests/spec.rs:83`；`arbitrary_chunk_boundaries_are_equivalent` `tests/spec.rs:101` | `cargo test --release --offline -q`：`test bitplanes_match_bit_by_bit_reference ... ok` / `test bitplane_layout_is_lsb_first ... ok` / `test arbitrary_chunk_boundaries_are_equivalent ... ok` / `test result: ok. 8 passed; 0 failed ... finished in 0.03s`，退出码 0 |
| C2 | 布局为 LSB-first：样本 i 的第 p 位落到平面 p 的第 i/8 字节第 i%8 位；尾部样本位补 0 | 转置换映射（输入 bit `8j+p` → 输出打包 bit `8p+j`）`src/lib.rs:47-64`；散布写 `out[offset]`（`offset=k+p*pl`）`src/lib.rs:88-94`；尾部零补组 `src/lib.rs:198-213` | `bitplane_layout_is_lsb_first` `tests/spec.rs:83`（断言 `out[p]==1<<p`、`out2[0]==0xff`）；`tail_without_full_group_is_zero_padded` `tests/spec.rs:123`（n=1,3,7 时每平面尾字节 `0xff>>(8-n)`、popcount=`8*n`） | `test bitplane_layout_is_lsb_first ... ok`；`test tail_without_full_group_is_zero_padded ... ok`。`cargo run --release --offline --bin bench` 小样本原始行：`bytes=1 ... popcount=5 checksum=0x0101000100010002 digest0=0x...0001`；`bytes=7 ... popcount=27 ... digest0=0x...0045`；`bytes=9 ... popcount=33 ... digest0=0x...00c5`（与逐位参照手算一致） |
| C3 | 五类输入全部正确：空输入、长度非 8 倍数、尾部不足一组、全零与全一、两路完全相同 | 空流走 `total=0/pl=0/required=0` 路径 `src/lib.rs:108-127,216-224`；任意长度分组与尾组 `src/lib.rs:174-213`；图案由测试现场生成 | `bitplanes_match_bit_by_bit_reference` 对 n∈{0,1,2,7,8,9,15,16,17,63,64,65,255,1000} 逐长度跑随机 LCG、全零/全一互异、`0xAA/0x55`、`same,same` 四类 | 该测试 `... ok`；其中 n=0 由 `faults_are_reported` 末行 `plane_xor(&[], &mut []).unwrap() == Summary::default()` 覆盖：`test faults_are_reported ... ok` |
| C4 | 畸形（两路长度不一致、输出缓冲尺寸不符、切点落在平面字中间、尾部只剩几字节）不得崩溃/越界，拒绝后入口仍可继续 | 先逐片核对 `a.len()==b.len()` 否则 `LengthMismatch` `src/lib.rs:109-118`；再核对 `out.len()==8*plane_len(total)` 否则 `OutputSize` `src/lib.rs:120-127`；全部校验通过后才写 `out`；跨片进位 `carry[8]`/`carry_n≤7` `src/lib.rs:135-196`，所有切片范围由 `i+8<=n` 与 `take=need.min(n)` 限定，无 `.unwrap()` 越界路径 | `faults_are_reported` `tests/spec.rs:137`（8≠4 → LengthMismatch；out 7/16 → OutputSize；合法 8 → Ok；空 → default）；`calls_are_independent` `tests/spec.rs:156`（大调用后小调用结果恒定） | `test faults_are_reported ... ok`；`test calls_are_independent ... ok`。仓库外探针另做 20 轮“畸形→合法”恢复、多片 mismatch 位于中/末片、out 长度 0/1/7/9/15/17/64 矩阵，全部按预期 `Err` 且恢复后与参照一致：`[C] 畸形分类（含多片/空流）、拒绝后恢复、缓冲全覆写与反复复用全部通过` |
| C5 | 任意字节边界切块（含切在 8 样本平面字中间）结果与单块逐条相同；尾部进位不丢 | 全局组号 `group_k` 单调；片首用 `carry` 与新片凑满组 `src/lib.rs:143-170`，片内完整组快路径 `src/lib.rs:172-188`，片尾留进位 `src/lib.rs:190-195`，流末补发零补尾组 `src/lib.rs:198-213` | `arbitrary_chunk_boundaries_are_equivalent` `tests/spec.rs:101`：n∈{9,64,1000}，step∈{1,2,3,5,7,8,13}，逐切分比较 `out` 与 `Summary` | `test arbitrary_chunk_boundaries_are_equivalent ... ok`（测试内断言 `切块 {} 字节时平面/摘要不一致` 均未触发） |
| C6 | 八线程并发结果与单线程逐条一致、无数据竞争 | 函数无 `static`/原子/可变共享状态，全部中间量为栈上局部变量；`chunks`/输入切片只读共享，`out` 由各调用方自有；无 `unsafe` | `concurrent_calls_agree` `tests/spec.rs:168`：8 线程各持独立 `out`，每线程 3 轮 4096 字节调用并比对 `want`/`wsum` | `test concurrent_calls_agree ... ok`。仓库外探针：`[D2] 8 线程 × 200 次结果与单线程逐位一致；并发窗口堆分配 = 0`；`[D3] 16 线程 × 50 轮混合随机负载全部与参照一致`；ThreadSanitizer（nightly `-Z sanitizer=thread`）插桩运行全部功能/并发阶段，51 条报告全部位于探针自身 E4 的 libstd 线程生命周期/`free` 收尾（预编译 std 未插桩的已知噪声），**无一条栈帧涉及 `q25_bitplanexor`/`plane_xor`** |
| C7 | 单核吞吐 ≥ 300 MB/s | 热点为每 8 字节一次 SWAR 转置（约十余条整数指令）+ 两次未对齐 u64 加载异或 + 8 路散布与摘要累加；`#[inline(always)]`，release `opt-level=3/lto=true/codegen-units=1`（沿用 `Cargo.toml` 既有 profile） | `throughput_floor` `tests/spec.rs:191`（4 MiB LCG(31/32)，best-of-5，断言 `mbps >= 300.0`） | `cargo test --release --offline -- --nocapture throughput_floor` 原始行：`throughput 1149.1 MB/s` / `test throughput_floor ... ok`（同机另有十余个并发 agent 负载时测得，余量约 3.8 倍）；`cargo run --release --offline --bin bench`：`bulk bytes=4194304 mb_per_s=1320.9 checksum=0x7e0f8100c3f6bb33`（多次运行 checksum 恒定）；仓库外同法 best-of-5：`[E1] ... 4MiB best-of-5: 1148.0 MiB/s (best 3.484 ms) 门槛 300 => PASS` |
| C8 | 八路并发下额外常驻 ≤ 64 KB | `plane_xor` 内零堆分配：无 `Vec/String/Box`，工作集仅 `digest[8]`+`word_acc[8]`（128 B）、`carry[8]` 与标量（每调用栈帧约两百字节）；输出缓冲为宿主传入，不计组件额外常驻 | 官方并发测试每线程仅分配宿主侧 `out`（4096 B）；仓库外用计数全局分配器在并发窗口统计 | 计数分配器原始行：`[D1] 单线程 50 次 1 MiB 调用堆分配次数 = 0`；`[D2] ... 并发窗口堆分配 = 0（额外常驻仅栈上百字节级）`。8 线程组件自身活动常驻 ≪ 64 KB 预算 |
| C9 | 常驻放宽一倍时吞吐相应翻倍；不得内存/吞吐两头不达标 | 单遍流式、无随规模增长的暂存缓冲，吞吐由转置/加载内核决定，单位字节耗时与规模无关（见 E2 曲线）；8 路并发聚合随核数扩展且无共享中间量互踩（E4） | 仓库外规模包络与并发聚合探针（`~/scratch_bpx_verify`，路径依赖本 crate，不属于交付仓库） | 规模曲线 best-of-7（ns/B 对 1→64 MiB 基本持平）：`1MiB 0.817` / `2MiB 0.823` / `4MiB 0.817` / `8MiB 0.858` / `16MiB 0.839` / `32MiB 0.853` / `64MiB 0.872` ns/B，吞吐全程 `1093~1167 MiB/s`；切块代价：`step=64 → 1100.2 MiB/s`、`step=257 → 1070.3 MiB/s`、极端 `step=1`（4,194,304 片）仍 `311.9 MiB/s` 且结果正确；并发聚合：`[E4] 单路 1MiB ... 1149.3 MiB/s；8 路×5 轮聚合 5756.7 MiB/s (墙钟 6.948 ms)`（约单路 5.0 倍）。结论：在近零常驻下已达门槛约 3.8 倍，不存在以大常驻换吞吐的路径，64 KB 与 300 MB/s 两闸门同时满足 |
| C10 | 仅标准库、无第三方 crate、离线可复现 | `Cargo.toml` `[dependencies]` 为空；代码仅用 `core`/`std` 基础整数、切片与数组 | README 两条命令均带 `--offline` | `cargo build --release --offline` → `Finished release profile [optimized] target(s)`；上表两条验收命令均在 `--offline` 下退出码 0 |

## 实现要点

- **单遍流式 + 8×8 SWAR 转置**：每 8 个逐字节异或结果打包成一个 u64，经三段掩码移位
  （`0x00AA..`/`0xCCCC..`/`0xF0F0..`）一次性转置成 8 个平面字节；该置换可用 64 个
  单位向量逐一证明输入 bit `8j+p` 正确落到输出 bit `8p+j`，并通过 200 万随机向量
  与结构化图案差分。
- **任意切块的进位协议**：跨片只保留至多 7 个未凑组的异或字节；片首先补组、片内
  走 8 字节未对齐加载快路径、片尾留进位；全局组号同时决定平面写偏移与摘要字 lane，
  切点落在平面字中间也不会整体错位，流末不足一组以零补齐。
- **摘要融合**：每个平面维护小端 u64 字累加器 `word_acc[p]`，组内字节按 `k%8`
  放入对应 lane，每 8 组并入 `digest[p]`，末尾并入残余字——与只读参照的
  “逐字节 `<<8*(i%8)`、每 8 字节异或”运算序列完全对应；popcount 直接取打包
  x 的 `count_ones`（转置不改变置位总数，尾组补零不影响）；checksum 按
  `total + Σ rotate_left(digest[p], 8p)` 模 2^64 计算。
- **资源与并发**：零堆分配、零全局可变状态、零 `unsafe`；`cargo test` 8 项全过，
  另有 4152 个差分/切分用例（含与 `tests/spec.rs::slow` 逐字移植参照的三方比对）、
  畸形矩阵、缓冲覆写/复用、8/16 线程并发与计数分配器取证全部通过。

## 约定

- 只允许使用标准库，不引入第三方 crate，离线构建。
- 验收命令：`cd q25_bitplanexor && cargo test --release --offline -q`。
- 指标只认测试与 `bench` 打印的原始输出，不接受口头结论。
