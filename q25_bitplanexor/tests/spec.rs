//! 行为测试：平面布局、任意切块、尾部进位、非法分流、并发与吞吐。
use q25_bitplanexor::{plane_len, plane_xor, Fault, Summary, PLANES};

fn lcg(seed: u64, n: usize) -> Vec<u8> {
    let mut s = seed | 1;
    let mut out = Vec::with_capacity(n);
    for _ in 0..n {
        s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        out.push((s >> 33) as u8);
    }
    out
}

fn run(a: &[u8], b: &[u8]) -> (Vec<u8>, Summary) {
    let mut out = vec![0u8; plane_len(a.len()) * PLANES];
    let chunks: [(&[u8], &[u8]); 1] = [(a, b)];
    let sum = plane_xor(&chunks, &mut out).expect("合法输入不应被拒");
    (out, sum)
}

/// 逐位参照：一位一位摆放平面，再按小端 u64 逐字求摘要。
fn slow(a: &[u8], b: &[u8]) -> (Vec<u8>, Summary) {
    assert_eq!(a.len(), b.len());
    let total = a.len();
    let pl = plane_len(total);
    let mut out = vec![0u8; pl * PLANES];
    for i in 0..total {
        let x = a[i] ^ b[i];
        for p in 0..PLANES {
            if (x >> p) & 1 == 1 {
                out[p * pl + i / 8] |= 1u8 << (i % 8);
            }
        }
    }
    let mut digest = [0u64; PLANES];
    let mut popcount = 0u64;
    for p in 0..PLANES {
        let plane = &out[p * pl..(p + 1) * pl];
        popcount += plane.iter().map(|v| v.count_ones() as u64).sum::<u64>();
        let mut acc = 0u64;
        for (i, &byte) in plane.iter().enumerate() {
            acc ^= (byte as u64) << (8 * (i % 8));
            if i % 8 == 7 {
                digest[p] ^= acc;
                acc = 0;
            }
        }
        digest[p] ^= acc;
    }
    let mut checksum = total as u64;
    for p in 0..PLANES {
        checksum = checksum.wrapping_add(digest[p].rotate_left(8 * p as u32));
    }
    (out, Summary { plane_digest: digest, popcount, checksum })
}

fn check_same(a: &[u8], b: &[u8]) {
    let (out, sum) = run(a, b);
    let (want, wsum) = slow(a, b);
    assert_eq!(out, want, "平面布局不一致，长度 {}", a.len());
    assert_eq!(sum.popcount, wsum.popcount, "置位数不一致，长度 {}", a.len());
    assert_eq!(sum.plane_digest, wsum.plane_digest, "平面摘要不一致，长度 {}", a.len());
    assert_eq!(sum.checksum, wsum.checksum, "校验值不一致，长度 {}", a.len());
}

#[test]
fn bitplanes_match_bit_by_bit_reference() {
    for &n in &[0usize, 1, 2, 7, 8, 9, 15, 16, 17, 63, 64, 65, 255, 1000] {
        let a = lcg(n as u64 + 1, n);
        let b = lcg(n as u64 + 777, n);
        check_same(&a, &b);
        let za = vec![0u8; n];
        let zb = vec![0xffu8; n];
        check_same(&za, &zb);
        let aa = vec![0xAAu8; n];
        let bb = vec![0x55u8; n];
        check_same(&aa, &bb);
        let same = lcg(5, n);
        check_same(&same, &same);
    }
}

#[test]
fn bitplane_layout_is_lsb_first() {
    let a = [0x01u8, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80];
    let b = [0u8; 8];
    let (out, sum) = run(&a, &b);
    for p in 0..PLANES {
        assert_eq!(out[p], 1u8 << p, "第 {} 个平面应当只有最低位", p);
    }
    assert_eq!(sum.popcount, 8);
    let ones = [0x01u8; 8];
    let zeros = [0u8; 8];
    let (out2, _) = run(&ones, &zeros);
    assert_eq!(out2[0], 0xff);
    for p in 1..PLANES {
        assert_eq!(out2[p], 0x00);
    }
}

#[test]
fn arbitrary_chunk_boundaries_are_equivalent() {
    for &n in &[9usize, 64, 1000] {
        let a = lcg(11, n);
        let b = lcg(22, n);
        let (want, wsum) = run(&a, &b);
        for &step in &[1usize, 2, 3, 5, 7, 8, 13] {
            let mut chunks: Vec<(&[u8], &[u8])> = Vec::new();
            let mut i = 0;
            while i < n {
                let j = (i + step).min(n);
                chunks.push((&a[i..j], &b[i..j]));
                i = j;
            }
            let mut out = vec![0u8; plane_len(n) * PLANES];
            let sum = plane_xor(&chunks, &mut out).unwrap();
            assert_eq!(out, want, "切块 {} 字节时平面不一致", step);
            assert_eq!(sum, wsum, "切块 {} 字节时摘要不一致", step);
        }
    }
}

#[test]
fn tail_without_full_group_is_zero_padded() {
    for &n in &[1usize, 3, 7] {
        let a = vec![0xffu8; n];
        let b = vec![0x00u8; n];
        let (out, sum) = run(&a, &b);
        let want = 0xffu8 >> (8 - n);
        for p in 0..PLANES {
            assert_eq!(out[p], want, "长度 {} 的第 {} 个平面尾部应补零", n, p);
        }
        assert_eq!(sum.popcount, 8 * n as u64);
    }
}

#[test]
fn faults_are_reported() {
    let a = [1u8, 2, 3, 4, 5, 6, 7, 8];
    let b = [0u8; 4];
    let ca: &[u8] = &a;
    let cb: &[u8] = &b;
    let mut out = vec![0u8; 8];
    assert_eq!(plane_xor(&[(ca, cb)], &mut out), Err(Fault::LengthMismatch));
    let full = [0u8; 8];
    let cf: &[u8] = &full;
    let mut short = vec![0u8; 7];
    assert_eq!(plane_xor(&[(ca, cf)], &mut short), Err(Fault::OutputSize));
    let mut long = vec![0u8; 16];
    assert_eq!(plane_xor(&[(ca, cf)], &mut long), Err(Fault::OutputSize));
    let mut ok = vec![0u8; 8];
    assert!(plane_xor(&[(ca, cf)], &mut ok).is_ok());
    assert_eq!(plane_xor(&[], &mut []).unwrap(), Summary::default());
}

#[test]
fn calls_are_independent() {
    let a = lcg(7, 100);
    let b = lcg(9, 100);
    let (o1, s1) = run(&a, &b);
    let big = lcg(3, 4096);
    let _ = run(&big, &big);
    let (o2, s2) = run(&a, &b);
    assert_eq!(o1, o2);
    assert_eq!(s1, s2);
}

#[test]
fn concurrent_calls_agree() {
    let a = lcg(101, 4096);
    let b = lcg(202, 4096);
    let (want, wsum) = run(&a, &b);
    std::thread::scope(|scope| {
        for k in 0..8 {
            let ar: &[u8] = &a;
            let br: &[u8] = &b;
            let want = &want;
            let wsum = &wsum;
            scope.spawn(move || {
                let mut out = vec![0u8; plane_len(ar.len()) * PLANES];
                for _ in 0..3 {
                    let sum = plane_xor(&[(ar, br)], &mut out).unwrap();
                    assert_eq!(&out, want, "第 {} 路输出不一致", k);
                    assert_eq!(&sum, wsum, "第 {} 路摘要不一致", k);
                }
            });
        }
    });
}

#[test]
fn throughput_floor() {
    let n = 4 << 20;
    let a = lcg(31, n);
    let b = lcg(32, n);
    let ca: &[u8] = &a;
    let cb: &[u8] = &b;
    let mut out = vec![0u8; plane_len(n) * PLANES];
    let mut best = f64::INFINITY;
    for _ in 0..5 {
        let started = std::time::Instant::now();
        let _ = plane_xor(&[(ca, cb)], &mut out).unwrap();
        let dt = started.elapsed().as_secs_f64();
        if dt < best {
            best = dt;
        }
    }
    let mbps = (n as f64) / best / (1024.0 * 1024.0);
    assert!(mbps >= 300.0, "单核吞吐只有 {:.1} MB/s", mbps);
    println!("throughput {:.1} MB/s", mbps);
}
