
import time

import cases
import core


def main():
    for case in ("none", "single", "gapped", "adjacent", "overlap", "full", "ragged"):
        sh, ne = cases.shards(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.merge(sh)
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s shards=%d edits=%d runs=%d covered=%d shadowed=%d ms=%.3f digest=0x%08x"
              % (case, len(sh), ne, got["runs"], got["covered"], got["shadowed"], dt,
                 got["digest"]))
    sh, ne = cases.shards("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.merge(sh)
        dt = time.perf_counter() - t0
        rate = ne / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk shards=%d edits=%d edits_per_s=%.0f" % (len(sh), ne, best))
    print("done")


if __name__ == "__main__":
    main()
