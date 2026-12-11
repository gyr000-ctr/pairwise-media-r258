//! 位平面异或：把两路等长字节流按位展开成八个位平面后逐位异或。
//!
//! 语义（与仓库内的只读参照一致）：
//! - 两路按给定顺序拼接成两条等长字节流，逐字节异或得到 x；
//! - x 的第 i 个字节的第 p 位（p = 0..7）写到第 p 个位平面的第 i/8 个字节的第 i%8 位；
//!   调用方按 8 个平面连续摆放，每个平面 plane_len(total) 字节；
//! - 不足一个 8 字节组的尾部样本位按 0 补齐；
//! - 每个平面的摘要 = 该平面按小端 u64 逐字异或（尾部不足一字按 0 补齐）；
//! - popcount = 所有平面里 1 的个数之和；
//! - checksum = total 依次累加 rotate_left(plane_digest[p], 8p)（模 2^64）。
//!
//! 非法输入一律拒绝（返回 Err），且拒绝之后入口仍可继续处理后续合法输入：
//! 某一片两路长度不同、输出缓冲长度不等于 8 * plane_len(total)。
//!
//! 实现要点：
//! - 单遍流式：按全局样本序号把字节每 8 个组成一组，用一次 8x8 位矩阵转置
//!   （SWAR  butterfly，64 个单位向量可逐一证明映射正确）把一组 x 字节变成
//!   8 个平面字节，直接散布到 `out` 的八个平面；
//! - 任意切块：跨片保留至多 7 个尚未凑满一组的异或字节作为进位，切点落在
//!   平面字（8 样本组）中间也不会错位，尾部不足一组以 0 补齐；
//! - 摘要在同一遍里按平面维护小端 u64 字累加器，不做第二遍扫描、不分配堆内存；
//! - 所有中间量都是调用栈上的局部变量，函数无任何共享可变状态，可被多线程
//!   以各自的输入/输出并发调用。

pub const PLANES: usize = 8;

/// 单个位平面的字节数：样本总数按 8 向上取整。
pub fn plane_len(total: usize) -> usize {
    total / 8 + if total % 8 == 0 { 0 } else { 1 }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Fault {
    /// 某一片两路长度不同。
    LengthMismatch,
    /// 输出缓冲不是 8 * plane_len(total) 字节。
    OutputSize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct Summary {
    pub plane_digest: [u64; PLANES],
    pub popcount: u64,
    pub checksum: u64,
}

/// 8x8 位矩阵转置。
///
/// 入参 `m` 按小端打包 8 个输入字节：第 `j` 个输入字节（样本组内第 j 个样本）
/// 占据 bit `8j..8j+8`，其中第 `p` 位是该样本的第 p 个平面位。
/// 返回值同样按小端打包 8 个平面字节：输出第 `p` 字节的第 `j` 位等于
/// 输入 bit `8j+p`，即 `y[p]` 的第 j 位收集第 j 个样本的第 p 位。
///
/// 三段掩码移位交换构成完整的转置置换；仅使用整数运算，任何目标平台可用。
#[inline(always)]
fn transpose8(mut x: u64) -> u64 {
    let mut t = (x ^ (x >> 7)) & 0x00AA_00AA_00AA_00AAu64;
    x ^= t ^ (t << 7);
    t = (x ^ (x >> 14)) & 0x0000_CCCC_0000_CCCCu64;
    x ^= t ^ (t << 14);
    t = (x ^ (x >> 28)) & 0x0000_0000_F0F0_F0F0u64;
    x ^= t ^ (t << 28);
    x
}

/// 发射一个完整的 8 样本组（`m` 为 8 个逐字节异或结果的小端打包）。
///
/// `k` 是该组的全局序号，同时也是每个平面内的字节序号；`pl` 是每个平面的
/// 字节数。结果字节直接写入 `out[p * pl + k]`，并顺带累积平面摘要与总置位数。
#[inline(always)]
fn emit_group(
    m: u64,
    k: usize,
    pl: usize,
    out: &mut [u8],
    digest: &mut [u64; PLANES],
    word_acc: &mut [u64; PLANES],
    popcount: &mut u64,
) {
    let y = transpose8(m).to_le_bytes();

    // 8 个输入字节的全部置位恰好分布到 8 个平面字节中，故总置位数就是 m 的
    // 置位数（尾部补零组的填充位为 0，不影响计数）。
    *popcount = popcount.wrapping_add(m.count_ones() as u64);

    // 平面摘要按小端 u64 逐字异或：组序号 k 在一个摘要字内对应字节 lane k%8。
    let lane_shift = ((k & 7) as u32) * 8;
    let mut offset = k;
    for p in 0..PLANES {
        let yp = y[p];
        out[offset] = yp;
        word_acc[p] ^= (yp as u64) << lane_shift;
        offset += pl;
    }

    // 每凑满 8 个平面字节（一个小端 u64 摘要字）就并入该平面摘要。
    if k & 7 == 7 {
        for p in 0..PLANES {
            digest[p] ^= word_acc[p];
            word_acc[p] = 0;
        }
    }
}

/// 按位平面展开并逐位异或；chunks 里每一项是同一段两路的字节。
pub fn plane_xor(chunks: &[(&[u8], &[u8])], out: &mut [u8]) -> Result<Summary, Fault> {
    // ---- 输入校验：先逐片核对两路等长，再核对输出缓冲尺寸。 ----
    let mut total = 0usize;
    for (a, b) in chunks {
        if a.len() != b.len() {
            return Err(Fault::LengthMismatch);
        }
        total = match total.checked_add(a.len()) {
            Some(t) => t,
            // 真实切片不可能使总长度溢出；若真发生，输出缓冲也无从满足。
            None => return Err(Fault::OutputSize),
        };
    }

    let pl = plane_len(total);
    let required = match pl.checked_mul(PLANES) {
        Some(n) => n,
        None => return Err(Fault::OutputSize),
    };
    if out.len() != required {
        return Err(Fault::OutputSize);
    }

    // ---- 单遍流式展开 ----
    let mut digest = [0u64; PLANES];
    let mut word_acc = [0u64; PLANES];
    let mut popcount = 0u64;
    let mut group_k = 0usize;

    // 跨片进位：尚未凑满 8 个样本的异或字节，有效长度 carry_n（0..7）。
    let mut carry = [0u8; 8];
    let mut carry_n = 0usize;

    for (a, b) in chunks {
        let n = a.len();
        let mut i = 0usize;

        // 1) 先用上一片留下的进位与本片开头凑满一个 8 样本组。
        if carry_n > 0 {
            let need = PLANES - carry_n;
            let take = need.min(n);
            for j in 0..take {
                carry[carry_n + j] = a[i + j] ^ b[i + j];
            }
            carry_n += take;
            i += take;

            if carry_n == PLANES {
                let m = u64::from_le_bytes(carry);
                emit_group(
                    m,
                    group_k,
                    pl,
                    out,
                    &mut digest,
                    &mut word_acc,
                    &mut popcount,
                );
                group_k += 1;
                carry_n = 0;
            }
            if i == n {
                continue;
            }
        }

        // 2) 本片剩余部分按完整 8 字节组直接处理（热点路径：两次未对齐 u64
        //    加载后异或，无逐字节循环、无堆分配）。
        while i + PLANES <= n {
            let ma = u64::from_le_bytes(a[i..i + PLANES].try_into().unwrap());
            let mb = u64::from_le_bytes(b[i..i + PLANES].try_into().unwrap());
            emit_group(
                ma ^ mb,
                group_k,
                pl,
                out,
                &mut digest,
                &mut word_acc,
                &mut popcount,
            );
            group_k += 1;
            i += PLANES;
        }

        // 3) 本片尾部不足 8 字节的部分留作下一片的进位。
        while i < n {
            carry[carry_n] = a[i] ^ b[i];
            carry_n += 1;
            i += 1;
        }
    }

    // 4) 整条流末尾仍有不足一组的样本：缺失位按 0 补齐后发射最后一组。
    if carry_n > 0 {
        let mut m = 0u64;
        for j in 0..carry_n {
            m |= (carry[j] as u64) << (8 * j);
        }
        emit_group(
            m,
            group_k,
            pl,
            out,
            &mut digest,
            &mut word_acc,
            &mut popcount,
        );
    }

    // 并入每个平面最后一个不足 8 字节的摘要字（字节 lane 缺失即 0）。
    for p in 0..PLANES {
        digest[p] ^= word_acc[p];
    }

    // checksum = total + Σ rotate_left(digest[p], 8p)，模 2^64。
    let mut checksum = total as u64;
    for p in 0..PLANES {
        checksum = checksum.wrapping_add(digest[p].rotate_left((8 * p) as u32));
    }

    Ok(Summary {
        plane_digest: digest,
        popcount,
        checksum,
    })
}
