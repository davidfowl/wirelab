"""Keep failures even when the failed host could not supply its writer clocks."""
from pathlib import Path
import sys

from . import control
from .capture import plan
from ..replay import report, verify_order
from ...replay import SECOND, require

HERE = Path(__file__).parent


def series(data, reverse):
    order = plan(reverse)
    final = data[-1]
    require(final["reverse"] is reverse and final["loaded_attempts"] == 9, "incomplete priority sweep")
    cpus = data[0]["cpus"]
    for row, (phase, diagnostic, level) in zip(data[:-2], order, strict=True):
        p = row["priority"]
        require(row["free"] > 0 and row["cpus"] == cpus and row["level"] == level, "invalid host")
        if row["verdict"].get("error") == "waiting for ready":
            require(p == {} and phase == "during", "unexpected ready timeout")
            continue
        require(p["server"] == level and p["client"] == 0,
                "wrong endpoint priority")
        jobs = report.JOBS if phase == "during" else set()
        require(p["compilers"] == dict.fromkeys(jobs, 0), "wrong compiler priority")
        require(p["departed"] == 0 and len(p["threads"]) == 1 and
                p["threads"][0][0] == level and p["threads"][0][1] > 0, "thread snapshot")
    return report.episode(data, plan=[(phase, 0, 0, traced) for phase, traced, _ in order],
                          retain_incomplete=True)


def describe(number, row):
    if not row["portable"]:
        print(number, row["level"], row["verdict"]["error"])
        return
    start = round(row["portable"]["2"]["origin"] * SECOND)

    def ms(value):
        return "-" if not value else f"{(value - start)/1e6:.2f}"

    def delay(key):
        a, b = row["client"][key]
        return f"{(b[2]-a[2])/1e6:.2f}"

    for key in sorted(row["client"]):
        d = row.get("decision" if key == "2" else "third", {})
        stamp = row["reports"].get(key)
        print(number, row["level"], key, delay(key), ms(row.get("clock", {}).get("arm")),
              ms(d.get("checked")), ms(round(row["portable"][key]["stamps"][1] * SECOND)),
              ms(stamp["after"][0] if stamp else None), row["points"][key][-1]["received"])


def compare(folder):
    pins, failures, full = None, [], []
    for reverse, name, forced in ((False, "one", "controls"), (True, "two", "reverse")):
        rows = report.records(folder / f"{name}.jsonl")
        if pins is None:
            pins = rows[-1]["hosts"]
        require(rows[-1]["hosts"] == pins, "different hosts")
        failures.extend((name, *item) for item in series(rows, reverse))
        print(name, "row nice reader runnable_ms arm_ms final_check_ms EOF_ms observed_ms bytes")
        for number, row in enumerate(rows[:-2], 1):
            if row["phase"] == "during":
                describe(number, row)
            if "clock" in row:
                full.append(row)
        holds = report.records(folder / f"{forced}.jsonl")
        report.separate(holds, pins, modes=report.MODES[::-1] if reverse else report.MODES)
        full.extend(holds)
    offsets = report.records(folder / "offset.jsonl")
    failures.extend(control.verify(offsets, pins[1]))
    full.extend(offsets)
    print("Lean FIFO samples", report.check_lean(full))
    print("Lean report pairs and ambiguous brackets", *verify_order(full))
    return failures


if __name__ == "__main__":
    failures = compare(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    print("misses", failures)
    raise SystemExit(int(bool(failures)))
