"""Check the retained witnesses and summarize both sets of paired launches."""
from collections import Counter
import json
from statistics import median

from tests.server.admission.busy_gap.report import split_wait
from . import control
from .report import HERE, LIMIT, interval, joined, offsets, progress, prove, schedule, unsigned


def validate(row, name, split, stamped):
    if row["name"] != name or row["waiter_error"] is not None or row["pressure"]["slots"] != 128:
        raise ValueError("wrong launch or incomplete waiter")
    if any(k in row for k in ("tx_error", "inconclusive")):
        raise ValueError("incomplete timing evidence")
    failed, missed = row["failed"], row["misses"]
    unsigned(failed, row["unattempted"], row["replies"], row["client_cpu_ns"], row["send_samples"])
    if (failed != len(missed) or len({m["index"] for m in missed}) != failed or
            row["unattempted"] != sum(40 - m["number"] for m in missed) or
            row["replies"] + failed + row["unattempted"] != 128 * 41 or
            row["send_samples"] != row["replies"] + failed - 128):
        raise ValueError("inconsistent workload totals")
    for m in missed:
        w = m["worker"]
        if (m["error"] != "AssertionError(b'')" or m["observation"] != progress.order(w) or
                (m["index"], m["number"], m["failed"]) != (w["index"], w["number"], w["eof"]) or
                not (0 <= m["index"] < 128 and 1 <= m["number"] <= 40) or
                w["decision"] != "retire" or w["mark"] // 1000000 != w["stamp"] or
                w["observed"] != w["stamp"] or w["scan"] - w["stamp"] < 100 or
                not w["poll"] // 1000000 <= w["scan"] <= w["candidate"] // 1000000 or
                any(m[k] != v for k, v in split_wait(w).items())):
            raise ValueError("inconsistent EOF witness")
        progress.timeline.ordered(*(w[k] for k in ("replied", "mark", "poll", "candidate", "decision_ns",
                                                   "read_cancel", "shutdown", "close", "release")))
        progress.timeline.ordered(w["received"], w["follow"], w["sent"], w["eof"])
        if stamped and m["order"] != joined(m):
            raise ValueError("incorrect TX order")
    if not stamped:
        if "tx" in row or any("tx" in m for m in missed):
            raise ValueError("TX on a plain run")
        return [], []

    tx = row["tx"]
    if (tx["count"] != row["send_samples"] or tx["attempt_to_post_ms"] != row["send_ms"] or
            tx["long_send"] != row["long_samples"]):
        raise ValueError("attempt samples disagree")
    offset = offsets(row["before"], row["after"])
    samples = [tx["before"], tx["after"], *tx["crossings"], *(m["tx"] for m in missed)]
    seen = {}
    for r in samples:
        key = r["index"], r["number"]
        if seen.setdefault(key, r) != r or not (0 <= key[0] < 128 and 1 <= key[1] <= 40):
            raise ValueError("conflicting TX samples")
        progress.timeline.ordered(row["before"][2], r["verified"], r["attempt"], r["post"],
                                  r["end"], row["after"][0])
        if interval(r["record"], offset, split, r["number"], r["attempt"], r["end"]) != (r["lo"], r["hi"]):
            raise ValueError("incorrect clock interval")
    crossings = tx["crossings"]
    if (len(crossings) != tx["long_send"] or len({(r["index"], r["number"]) for r in crossings}) != len(crossings)
            or any(r["post"] - r["attempt"] < LIMIT for r in crossings)
            or any(r["post"] - r["attempt"] >= LIMIT and r not in crossings for r in samples)
            or sum(r["lo"] - r["attempt"] >= LIMIT for r in crossings) != tx["long_before"]
            or sum(r["post"] - r["hi"] >= LIMIT for r in crossings) != tx["long_after"]):
        raise ValueError("incorrect threshold classification")
    return [(split, r) for r in seen.values()], [(m["tx"], m["worker"]) for m in missed if m["order"] == "crossed"]


def report(rows):
    samples, crossed = [], []
    for row, (name, case, mode) in zip(rows, schedule(), strict=True):
        records, losses = validate(row, name, case == "pipelined", mode == "tx")
        samples.extend(records)
        crossed.extend(losses)
    prove(samples, crossed)
    for case in ("observed", "pipelined"):
        for mode in ("plain", "tx"):
            group = [r for r in rows if r["name"].endswith(f"{case}-{mode}")]
            def mid(get):
                return round(median(get(r) for r in group), 3)
            print(case, mode, "verified, failed, not attempted, long sends:",
                  *(sum(r[k] for r in group) for k in ("replies", "failed", "unattempted", "long_samples")))
            print("median client/server CPU, p99 pause/reply, queue poll to accept, accept to reply ms:",
                  mid(lambda r: r["client_cpu_ns"] / 1e6), mid(lambda r: r["metrics"]["cpu_ns"] / 1e6),
                  mid(lambda r: r["pause_ms"]["99"]), mid(lambda r: r["reply_ms"]["99"]),
                  mid(lambda r: r["poll_to_accept_ms"]), mid(lambda r: r["accept_to_reply_ms"]))
            if mode == "tx":
                buckets = Counter()
                for r in group:
                    for t in r["tx"]["crossings"]:
                        key = (t["lo"] - t["attempt"] >= LIMIT, t["post"] - t["hi"] >= LIMIT)
                        buckets[key] += 1
                print("long before only, after only, both, neither:",
                      *(buckets[k] for k in ((True, False), (False, True), (True, True), (False, False))))
    print("waiter ms", min(r["waiter_ms"] for r in rows), max(r["waiter_ms"] for r in rows))
    print("losses", Counter(m.get("order", m["observation"]) for r in rows for m in r["misses"]))
    print("attempts crossing retirement", [(r["index"], r["number"], r["lo"] - w["close"]) for r, w in crossed])


if __name__ == "__main__":
    control.check(json.loads((HERE / "controls.json").read_text()))
    for label in ("first", "repeat"):
        print(label)
        report([json.loads(line) for line in (HERE / f"{label}.jsonl").read_text().splitlines()])
