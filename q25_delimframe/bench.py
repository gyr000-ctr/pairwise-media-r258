
import time

import cases
import core


def main():
    for case in ("none", "tiny", "uniform", "dense", "wide", "mixed"):
        raw, nf = cases.stream(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.analyze(cases.split(raw, "whole"))
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s bytes=%d frames=%d maxlen=%d staging=%d ms=%.3f crc=0x%08x"
              % (case, len(raw), got["frames"], got["max_len"], st["staging"], dt,
                 got["crc_xor"]))
    raw, _nf = cases.stream("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.analyze([raw])
        dt = time.perf_counter() - t0
        rate = len(raw) / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk bytes=%d bytes_per_s=%.0f" % (len(raw), best))
    print("done")


if __name__ == "__main__":
    main()
