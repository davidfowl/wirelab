"""Validate the saved observations. Preserve failures in any busy summary."""
import json
from statistics import median
from . import delayed, report

ROOT = report.HERE / "results"


def capture(folder):
    samples = []
    for name in ("verified", "held"):
        sample = report.control(folder / name, name == "held")
        print(name, *sample)
        samples.append(sample)
    rows = list(map(json.loads, (folder / "first.jsonl").read_text().splitlines()))
    failed = []
    for row, (name, case) in zip(rows, report.schedule(), strict=True):
        samples.extend(report.check(row, name))
        if row["failed"] or "inconclusive" in row:
            failed.append(name)
    for case in ("observed", "pipelined"):
        group = [r for r in rows if case in r["name"]]
        print(case, "verified, failed, unattempted",
              *(sum(r[k] for r in group) for k in ("replies", "failed", "unattempted")))
        print("median p99 pause, reply (ms)", *(median(r[k]["99"] for r in group) for k in ("pause_ms", "reply_ms")))
        print("median waiter total, start to accept, poll to accept, accept to reply (ms)",
              *(median(r[k] for r in group) for k in ("waiter_ms", "start_to_accept_ms",
                                                       "poll_to_accept_ms", "accept_to_reply_ms")))
        print("median client CPU, server CPU, allocated bytes, peak RSS",
              median(r["client_cpu_ns"] for r in group) / 1e6, median(r["server"]["cpu_ns"] for r in group) / 1e6,
              *(median(r["server"][k] for r in group) for k in ("allocated_bytes", "peak_rss_bytes")))
    report.prove(samples)
    return failed


def replay():
    failed = []
    for folder in (ROOT, ROOT / "integration"):
        print(folder.name)
        failed.extend(capture(folder))
    control = json.loads((ROOT / "delayed.json").read_text())
    samples = delayed.validate(control)
    print("delayed", samples[-1], "ns after send shutdown",
          control["misses"][0]["worker"]["follow"] - control["misses"][0]["worker"]["close"])
    report.prove(samples)
    if failed:
        raise SystemExit("Loss or incomplete evidence in " + ", ".join(failed))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    replay()
