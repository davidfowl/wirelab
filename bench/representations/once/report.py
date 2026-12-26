"""Check samples and report medians separately from within-pair percent changes."""
import csv
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
ENGINES = ("csharp", "blood", "rust")


def report(path, engines, cases, expected=4096):
    with (ROOT / path).open() as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 12 * len(engines) * len(cases)
    for name in engines:
        for case in cases:
            batch = [r for r in rows if r["engine"] == name and r["case"] == case]
            assert len({r["signature"] for r in batch}) == 1
            assert all(int(r["n"]) == expected for r in batch)
            paired = {(int(r["pair"]), r["build"]): r for r in batch}
            print(path, name, case, end=" ")
            for key in ("cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"):
                before, after = [[float(paired[p, build][key]) for p in range(6)]
                                 for build in ("before", "after")]
                changes = [100*(b/a-1) for a, b in zip(before, after)]
                print(f"{key} {median(before):.1f}→{median(after):.1f} "
                      f"({median(changes):+.1f}%, {sum(d<0 for d in changes)}/6)", end=" ")
            print()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    for prefix in ("", "pinned/"):
        for engine in ENGINES:
            report(prefix + engine + ".csv", [engine], ["small", "many", "wide", "echo"])
    report("selected.csv", ENGINES, ["selected"])
    report("blood-small.csv", ["blood"], ["small"], 32768)
    report("blood-many.csv", ["blood"], ["many"], 32768)
