"""Report the two arms without counting tiny controls as full uploads."""
import argparse
from pathlib import Path

from ...replay import data, verify
from .counts import ARMS


def compare(folder, digest):
    trials = verify(*data(folder), digest, eight=True, refund=True)
    for group in ("fixed", "chunks", "tiny", "full"):
        for mode in ARMS:
            rows = [r for r in trials if r["build"] == mode and
                    (r["work"].startswith(group) or group == "full" and r["work"] != "tiny")]
            replies = sum(r["served"] for r in rows)
            yield dict(work=group, mode=mode, starts=len(rows), served=replies,
                       growth_misses=sum(r["cold_miss"] for r in rows),
                       over_plan=sum(r["over_plan"] for r in rows),
                       over64=sum(r["over64"] for r in rows),
                       final_min_kib=min(r["quiet"] for r in rows),
                       final_max_kib=max(r["quiet"] for r in rows),
                       peak_kib=max(r["peak"] for r in rows),
                       cpu_us=round(sum(r["process_cpu_us"] for r in rows) / replies),
                       p99_ms=max(r["p99_ms"] for r in rows),
                       driver_ms=round(sum(r["driver_ns"] for r in rows) / 1e6),
                       queued_ms=round(sum(r["queued_ns"] for r in rows) / 1e6))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256", default=Path(__file__).with_name("sha256").read_text().strip())
    args = parser.parse_args()
    results = list(compare(args.folder, args.sha256))
    print(*results[0])
    for result in results:
        print(*result.values())
