use q25_bitplanexor::{plane_len, plane_xor, PLANES};

fn lcg(seed: u64, n: usize) -> Vec<u8> {
    let mut s = seed | 1;
    let mut out = Vec::with_capacity(n);
    for _ in 0..n {
        s = s.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        out.push((s >> 33) as u8);
    }
    out
}

fn main() {
    for &n in &[0usize, 1, 7, 8, 9, 4096] {
        let a = lcg(1, n);
        let b = lcg(2, n);
        let mut out = vec![0u8; plane_len(n) * PLANES];
        let ca: &[u8] = &a;
        let cb: &[u8] = &b;
        let sum = plane_xor(&[(ca, cb)], &mut out).unwrap();
        println!(
            "bytes={} planes={} popcount={} checksum=0x{:016x} digest0=0x{:016x}",
            n, PLANES, sum.popcount, sum.checksum, sum.plane_digest[0]
        );
    }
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
    println!(
        "bulk bytes={} mb_per_s={:.1} checksum=0x{:016x}",
        n,
        (n as f64) / best / (1024.0 * 1024.0),
        plane_xor(&[(ca, cb)], &mut out).unwrap().checksum
    );
    println!("done");
}
