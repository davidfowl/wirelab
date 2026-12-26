"""Check paired CPU, memory, allocation and wire results for issue #315."""
import csv
from math import isfinite
from pathlib import Path

from .control import CASES_TO_TIME
from bench.representations.once.report import ENGINES, report
from bench.representations.storage.report import CASES, allocations
from bench.representations.wire.framing.report import check


def validate(root):
    allocations(root)
    for trial in ("first", "repeat"):
        with (root / "csharp" / (trial + ".csv")).open() as source:
            for case, method, ns, size, delta, wins in check(csv.DictReader(source)):
                if case in ("root", "echo", "query"):
                    print(trial, case, method, ns, "ns", size, "B", delta, "%", wins, "/12")
    for engine in ENGINES:
        signatures = {}
        for folder, n, cases in (
            ("", 4096, [*CASES, "mixed", "pipeline", "split"]),
            ("repeat", 12288, ["small", "one", "large", "fixed", "mixed", "pipeline"]),
            ("current", 8192, ["small", "wide", "one", "large", "mixed"]),
            ("current/identical", 4096, CASES_TO_TIME),
            ("current/interleaved", 4096, CASES_TO_TIME),
        ):
            path = root / folder / (engine + ".csv")
            report(path, [engine], cases, n)
            with path.open() as source:
                for row in csv.DictReader(source):
                    signature = row["signature"]
                    assert signature and signatures.setdefault(row["case"], signature) == signature
                    for key in ("cpu_ns", "warm_kib", "rss_kib", "private_dirty_kib", "p50_us", "p99_us"):
                        value = float(row[key])
                        assert isfinite(value) and value > 0, (path, key)
                    assert float(row["p50_us"]) <= float(row["p99_us"])
    print("Allocation repeat after the worker change")
    # The Blood probe is independent of the Rattle worker implementation.
    with (root / "current" / "alloc.csv").open() as source:
        rows = list(csv.DictReader(source))
    values = {(r["engine"], r["case"], r["build"], int(r["repeat"])): float(r["bytes_per_exchange"])
              for r in rows}
    assert len(values) == len(rows) == 8 * len(CASES)
    for engine in ("csharp", "rust"):
        for case in CASES:
            pair = [sum(values[engine, case, build, i] for i in range(2)) / 2 for build in ("before", "after")]
            assert all(isfinite(n) and n > 0 for n in pair)
            print(engine, case, "B/exchange", *(round(n, 2) for n in pair))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    validate(Path(__file__).resolve().parent)
