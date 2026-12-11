# -*- coding: utf-8 -*-
"""q25_delimframe 扩展验证：五类场景 / 穷举切点 / 畸形矩阵 / 八线程 / 资源 / 两档一致。"""
import sys, os, random, threading, time, tracemalloc, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.chdir(HERE)

import cases
import core
import witness

FAILS = []
def need(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        FAILS.append(msg)

def exact(blob):
    i = 0; L = len(blob); cur = []
    frames = total = digest = max_len = 0
    kinds = [0] * 8
    while i < L:
        b = blob[i]
        if b != 0xFF:
            cur.append(b)
            if len(cur) > 1024: raise ValueError(1)
            i += 1; continue
        if i + 1 >= L: break
        nxt = blob[i + 1]
        if nxt == 0x00:
            cur.append(0xFF)
            if len(cur) > 1024: raise ValueError(1)
            i += 2
        elif nxt == 0xFF:
            if cur:
                n = len(cur); kind = cur[0]
                if kind > 7: raise ValueError(2)
                digest ^= zlib.crc32(bytes(cur)) & 0xFFFFFFFF
                frames += 1; total += n; kinds[kind] += 1
                if n > max_len: max_len = n
                cur = []
            i += 2
        else:
            raise ValueError(3)
    return {"frames": frames, "bytes": total, "crc_xor": digest & 0xFFFFFFFF,
            "by_kind": kinds, "max_len": max_len}

MODES = ("whole", "byte", "pairs", "ff")

# ---------- 1. 五类必测场景 ----------
print("\n== 1. 五类场景 ==")
# 空流
need(core.analyze([]) == {"frames":0,"bytes":0,"crc_xor":0,"by_kind":[0]*8,"max_len":0}, "空流 []")
need(core.analyze([b""]) == core.analyze([]), "空片段 [b''] 与 [] 一致")
# 空帧：连续 5 个空定界符 + 与真实帧混排
ef = cases.empty_frame() * 5
eef = exact(ef)
need(core.analyze([ef]) == eef == witness.analyze([ef]) and eef["frames"] == 0, "全空帧 x5 不计帧")
mixed_empty = cases.frame(0, b"ab") + cases.empty_frame()*3 + cases.frame(7, b"\xff") + cases.empty_frame()
need(core.analyze([mixed_empty]) == exact(mixed_empty) == witness.analyze([mixed_empty]), "空帧与真实帧混排")
# 密集转义
dense, nd = cases.stream("dense", 7)
for mode in MODES + ("random",):
    parts = cases.split(dense, mode, seed=5, k=9) if mode == "random" else cases.split(dense, mode)
    g = core.analyze(parts); e = exact(dense); w = witness.analyze(parts)
    need(g == e == w, "密集转义/%s frames=%d crc=0x%08x" % (mode, g["frames"], g["crc_xor"]))
# 近上限长帧：解码体恰为 1024（kind + 1023 载荷，载荷含大量 FF）
near = cases.frame(3, bytes([0xFF]*1023))
en = exact(near)
need(en["max_len"] == 1024 and en["frames"] == 1, "近上限长帧(体=1024) 参照 max_len=1024")
for mode in MODES + ("random",):
    parts = cases.split(near, mode, seed=2, k=4) if mode == "random" else cases.split(near, mode)
    need(core.analyze(parts) == en == witness.analyze(parts), "近上限长帧/%s" % mode)
# 批量长流
for cs, seed in (("long", 1), ("bulk", 12)):
    raw, nf = cases.stream(cs, seed)
    for mode in ("whole", "byte", "ff", "random"):
        parts = cases.split(raw, mode, seed=seed, k=13) if mode == "random" else cases.split(raw, mode)
        g = core.analyze(parts); e = exact(raw); w = witness.analyze(parts)
        need(g == e == w, "批量长流/%s/%s bytes=%d frames=%d" % (cs, mode, len(raw), g["frames"]))

# ---------- 2. 穷举全部两切点（多种子小流） ----------
print("\n== 2. 穷举两切点 ==")
total_pairs = 0
for seed in range(12):
    raw, _ = cases.stream("tiny", 100 + seed) if seed < 4 else (None, None)
    if raw is None:
        # 手工构造含密集转义/空帧的短流
        rnd = random.Random(seed)
        raw = b"".join(cases.frame(rnd.randrange(8), bytes(rnd.choice([0, 0xFF, rnd.randrange(256)]) for _ in range(rnd.randrange(0, 6))))
                       for _ in range(rnd.randrange(1, 6)))
        if seed % 3 == 0:
            raw += cases.empty_frame()
    exp = exact(raw)
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            parts = [raw[:i], raw[i:j], raw[j:]]
            g = core.analyze(parts)
            total_pairs += 1
            if g != exp:
                need(False, "穷举切点 seed=%d (%d,%d) 不一致 %r != %r" % (seed, i, j, g, exp))
                sys.exit(1)
need(True, "穷举两切点全部一致（共 %d 组）" % total_pairs)

# ---------- 3. 随机模糊：随机合法流 x 随机切法 ----------
print("\n== 3. 随机模糊 ==")
rnd = random.Random(20261212)
for t in range(300):
    nfr = rnd.randrange(1, 40)
    parts_blob = []
    for _ in range(nfr):
        kind = rnd.randrange(8)
        pay_len = rnd.choice([0, 1, 2, 5, 30, 200, 1023])
        pay = bytes(rnd.choice([0xFF, 0x00, 0x01, rnd.randrange(256)]) for _ in range(pay_len))
        parts_blob.append(cases.frame(kind, pay))
    if rnd.random() < 0.3:
        parts_blob.append(cases.empty_frame() * rnd.randrange(1, 4))
    raw = b"".join(parts_blob)
    exp = exact(raw)
    cuts = sorted(rnd.sample(range(1, len(raw)), rnd.randrange(1, min(12, len(raw))))) if len(raw) > 1 else []
    chunks = []; prev = 0
    for c in cuts:
        chunks.append(raw[prev:c]); prev = c
    chunks.append(raw[prev:])
    if rnd.random() < 0.3:
        chunks = [c for c in chunks if c != b""] or [b""]
    g = core.analyze(chunks)
    w = witness.analyze(chunks)
    if g != exp or w != exp:
        need(False, "fuzz %d 不一致 core=%r witness=%r exp=%r" % (t, g, w, exp)); sys.exit(1)
need(True, "300 组随机合法流 × 随机切分 三方一致")

# ---------- 4. 畸形矩阵：全部拒绝，且拒绝后可用 ----------
print("\n== 4. 畸形矩阵 ==")
bad_blobs = [
    ("kind8", cases.frame(8, b"\x01")),
    ("kind9", cases.frame(9, b"")),
    ("kind255", cases.frame(255, b"")),
    ("body1025", cases.frame(0, b"\x00" * 1024)),
    ("body1026ff", cases.frame(1, b"\xff" * 1025)),
    ("illegal_follow_02", b"\x00\xff\x02\xff\xff"),
    ("illegal_follow_7f", cases.frame(3, b"\xff") + b"\xff\x7f"),
    ("ff_follow_41", b"\x01\x02\xff\x41"),
    ("only_ff_01", b"\xff\x01"),
    ("split_delim_mid_bad_tail", b"\x03\x04\xff"),  # 末尾孤立 FF：残帧合法，不算畸形
]
# 最后一个是合法残帧，单独验证不报错
g_tail = core.analyze([bad_blobs[-1][1]])
need(g_tail == exact(bad_blobs[-1][1]) == {"frames":0,"bytes":0,"crc_xor":0,"by_kind":[0]*8,"max_len":0},
     "末尾孤立 FF 按残帧丢弃，不报错")
bad_blobs = bad_blobs[:-1]
reject_ok = 0
for name, blob in bad_blobs:
    for split_name, parts in (("whole", [blob]), ("byte", [blob[i:i+1] for i in range(len(blob))]),
                             ("cut-each-ff", cases.split(blob, "ff"))):
        try:
            core.analyze(parts)
            need(False, "畸形 %s/%s 未被拒绝" % (name, split_name))
        except ValueError as e:
            reject_ok += 1
        except Exception as e:
            need(False, "畸形 %s/%s 抛了非 ValueError: %r" % (name, split_name, e))
# 每个畸形的每个切点前缀也不得崩溃（切点任意）
for name, blob in bad_blobs:
    for cut in range(len(blob) + 1):
        pref = blob[:cut]
        try:
            core.analyze([pref])
            # 前缀可能恰好是合法残帧（异常仅在畸形字节被完整包含时）
            try:
                exact(pref)
            except ValueError:
                need(False, "畸形 %s 前缀 cut=%d 未拒绝" % (name, cut))
        except ValueError:
            pass
        except Exception as e:
            need(False, "畸形 %s 前缀 cut=%d 崩溃 %r" % (name, cut, e))
need(True, "畸形拒绝用例 %d 组（含整块/逐字节/ff切分/全部前缀）均抛 ValueError" % reject_ok)
good, _ = cases.stream("uniform", 31)
exp_good = exact(good)
for _ in range(3):
    need(core.analyze([good]) == exp_good, "拒绝后入口复算一致")
need(core.analyze([good]) == core.analyze(cases.split(good, "byte")), "拒绝后逐字节复算一致")

# ---------- 5. 八线程并发 ----------
print("\n== 5. 八线程并发 ==")
docs = []
for case, seed in (("tiny", 41), ("dense", 42), ("wide", 43), ("mixed", 44), ("uniform", 45)):
    d, _ = cases.stream(case, seed)
    docs.append((case, d, exact(d)))
errors = []
barrier = threading.Barrier(8)
def worker(k):
    try:
        barrier.wait()
        for r in range(6):
            case, d, e = docs[(k + r) % len(docs)]
            mode = ("whole", "byte", "pairs", "ff", "random", "random")[r]
            parts = cases.split(d, mode, seed=k*10+r, k=7) if mode == "random" else cases.split(d, mode)
            g = core.analyze(parts)
            if g != e:
                errors.append("thread %d case %s round %d mismatch" % (k, case, r))
            gw = core.analyze(parts, wide=True)
            if gw != e:
                errors.append("thread %d wide case %s round %d mismatch" % (k, case, r))
    except Exception as ex:
        errors.append("thread %d raised %r" % (k, ex))
ts = [threading.Thread(target=worker, args=(k,)) for k in range(8)]
t0 = time.perf_counter()
for t in ts: t.start()
for t in ts: t.join()
dt = (time.perf_counter() - t0) * 1000
need(not errors, "8 线程 x 6 轮（含 wide）结果与单线程一致，错误=%s（并发耗时 %.0f ms）" % (errors[:2], dt))

# 并发下共享同一计数器的统计不损坏
core.reset_stats()
errs2 = []
def stat_worker(k):
    try:
        _case, d, _e = docs[k % len(docs)]
        for _ in range(20):
            core.analyze([d])
    except Exception as ex:
        import traceback as _tb
        errs2.append(_tb.format_exc())
ts = [threading.Thread(target=stat_worker, args=(k,)) for k in range(8)]
for t in ts: t.start()
for t in ts: t.join()
st = core.stats()
# 每个线程跑 20 次、每次处理 docs[k%5]；每文档帧数固定，累加值必须精确等于总和。
per_doc_calls = {i: 0 for i in range(5)}
for k in range(8):
    for _ in range(20):
        per_doc_calls[k % 5] += 1
expected_frames = sum(docs[i][2]["frames"] * per_doc_calls[i] for i in range(5))
need(not errs2 and st["frames"] == expected_frames,
     "并发统计无异常且帧计数精确 %d==%d stats=%s errs=%s" % (st["frames"], expected_frames, st, errs2[:1]))

# ---------- 6. 资源：三档 tracemalloc 峰值 + staging ----------
print("\n== 6. 资源 ==")
base = cases.stream("bulk", 5)[0]
tiers = (("4KB", base[:4096]), ("256KB", (base * 2)[:1 << 18]), ("4MB", (base * 4)[:4 << 20]))
for name, blob in tiers:
    core.reset_stats()
    tracemalloc.start(); tracemalloc.reset_peak()
    r = core.analyze([blob])
    _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
    st = core.stats()
    need(peak <= 4096, "%s tracemalloc 峰值 %d <= 4096" % (name, peak))
    need(st["staging"] <= 4096, "%s staging 峰值 %d <= 4096" % (name, st["staging"]))
    need(st["bytes"] == len(blob) and st["frames"] == r["frames"],
         "%s stats bytes=%d(=%d) frames=%d" % (name, st["bytes"], len(blob), st["frames"]))

# ---------- 7. 两档一致性 + 缩放对照 ----------
print("\n== 7. wide 两档 ==")
for case in ("tiny", "uniform", "dense", "wide", "mixed", "long"):
    raw, _ = cases.stream(case, 11)
    for mode in ("whole", "byte", "pairs", "ff", "random"):
        parts = cases.split(raw, mode, seed=11, k=5) if mode == "random" else cases.split(raw, mode)
        need(core.analyze(parts) == core.analyze(parts, wide=True) == exact(raw),
             "wide 等价 %s/%s" % (case, mode))

print("\n==== 汇总: %d 个失败 ====" % len(FAILS))
if FAILS:
    for f in FAILS[:20]: print("  -", f)
    sys.exit(1)
print("EXTENDED ALL PASS")
