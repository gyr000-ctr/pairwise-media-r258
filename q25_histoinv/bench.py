
import time

import cases
import core


def main():
    for case in ("none", "single", "flat", "ramp", "noise", "spiky", "wide", "edge"):
        raw, exp = cases.stream(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.analyze(cases.split(raw, "whole"))
        dt = (time.perf_counter() - t0) * 1e3
        print("case=%s bytes=%d samples=%d pairs=%d mode=%d ms=%.3f hist=0x%08x"
              % (case, len(raw), got["n"], got["pairs"], got["mode"], dt, got["hist_crc"]))
    raw, exp = cases.stream("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.analyze([raw])
        dt = time.perf_counter() - t0
        rate = exp[0] / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk bytes=%d samples=%d samples_per_s=%.0f" % (len(raw), exp[0], best))
    print("done")


if __name__ == "__main__":
    main()
