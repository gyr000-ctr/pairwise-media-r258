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

pub const PLANES: usize = 8;

/// 单个位平面的字节数：样本总数按 8 向上取整。
pub fn plane_len(total: usize) -> usize {
    (total + 7) / 8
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

/// 按位平面展开并逐位异或；chunks 里每一项是同一段两路的字节。
pub fn plane_xor(chunks: &[(&[u8], &[u8])], out: &mut [u8]) -> Result<Summary, Fault> {
    let _ = (chunks, out);
    todo!("按位平面展开两路字节并逐位异或")
}
