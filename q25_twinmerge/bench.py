
import time

import cases
import core


def main():
    for case in ("none", "single", "dense", "sparse", "skew", "gaps", "dups", "ties"):
        a, b = cases.streams(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.pair(cases.split(a, "whole"), cases.split(b, "whole"))
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s a=%d b=%d pairs=%d ua=%d ub=%d skew=%d ms=%.3f"
              % (case, st["a"], st["b"], got["pairs"], got["unmatched_a"],
                 got["unmatched_b"], got["skew_sum"], dt))
    a, b = cases.streams("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.pair([a], [b])
        dt = time.perf_counter() - t0
        rate = (len(a) + len(b)) / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk bytes=%d bytes_per_s=%.0f" % (len(a) + len(b), best))
    print("done")


if __name__ == "__main__":
    main()
