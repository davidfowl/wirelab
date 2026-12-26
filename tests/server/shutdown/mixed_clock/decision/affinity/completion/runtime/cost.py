"""Compare two mixed-stop clock modes with one instrumented .NET build."""
import argparse
import json
from pathlib import Path
from statistics import median

from .replay import classify, clocks, replay, require


def compare(both, cpu):
    require(both[-1]["binaries"] == cpu[-1]["binaries"], "different .NET probes")
    require(both[-1]["outputs"] == cpu[-1]["outputs"] and both[-1]["exits"] == cpu[-1]["exits"],
            "different build results")
    require(both[-2]["end"] < cpu[0]["begin"], "expected serial captures")
    require(both[0]["cpus"] == cpu[0]["cpus"], "different CPUs")
    results = []
    for mode, archive in (("both", both), ("cpu", cpu)):
        rows = archive[:-1]
        traced = [r for r in rows if "runtime" in r]
        require(len(rows) == 8 and traced and all(r["worker_clock"] == mode for r in traced),
                "wrong clock comparison")
        require(all(r["binaries"] == archive[-1]["binaries"] for r in rows), "changed probe")
        for row, reference in zip(rows, both[:-1], strict=True):
            require(row["phase"] == reference["phase"] and row["masks"] == reference["masks"]
                    and row["cpus"] == reference["cpus"], "changed placement")
            if row["phase"] == "during":
                for key in ("2", "3"):
                    stamps = row["portable"][key]
                    for compiler in ("rattle", "blood"):
                        lo, hi = stamps["before"][compiler], stamps["after"][compiler]
                        require(type(lo) is int and type(hi) is int and
                                row["before"][compiler] <= lo < hi <= row["after"][compiler],
                                "no compiler progress around read")
        # Full replay stays mandatory for credit. Print surviving samples
        # from a partial archive for diagnosis and fail the command below.
        complete = len(traced) == len(rows)
        intervals = iter(replay(archive) if complete else clocks(traced))
        for i, row in enumerate(rows):
            if "runtime" not in row:
                results.append(dict(mode=mode, stop=i + 1, phase=row["phase"], samples=0,
                                    result=row["verdict"]["error"]))
                continue
            times = next(intervals)
            samples = [s for trace in row["runtime"].values() for s in trace.values() if s["worker"]]
            elapsed = [s["end"] - s["begin"] for s in samples]
            require(elapsed, "no live worker samples")
            waits = [end[2] - start[2] for start, end in row["client"].values()]
            results.append(dict(mode=mode, stop=i + 1, phase=row["phase"], result=classify(row),
                                samples=len(samples), median_us=median(elapsed) / 1000,
                                max_us=max(elapsed) / 1000,
                                client_wait_ms=sum(waits) / 1e6,
                                reset_ms=[p[1]["wall"] / 1e6 for p in times.values()]))
    return results


def read(path):
    return list(map(json.loads, path.read_text().splitlines()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("both", type=Path)
    parser.add_argument("cpu", type=Path)
    args = parser.parse_args()
    results = compare(read(args.both), read(args.cpu))
    for result in results:
        print(json.dumps(result))
    raise SystemExit(int(any(r["result"] != "passed" or not r["samples"] for r in results)))
