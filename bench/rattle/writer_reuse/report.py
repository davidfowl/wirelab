"""Check the schedule, print both latency clocks and replay the observed order."""
import argparse
import json
from pathlib import Path
import re

from conformance.writer_pressure import EARLY, LATE, PROBE_SECONDS, WRITE_SECONDS
from spec.vigil.check import HERE, judge_text

NS = 10**9
LIMIT = PROBE_SECONDS * NS
CASES = [(w, m) for w in (1, 2) for m in ("control", "stream", "pieces", "tight")]


def require(ok, label):
    if not ok:
        raise ValueError(label)


def check(row):
    slow = row["mode"] != "control"
    require(row["budget"] == (4 if row["mode"] in ("tight", "tight_stream") else 64 << 20), "holding budget")
    require((row["requests"], row["rate"]) == (1000, 1024), "workload")
    require(0 < row["recovery_ns"] <= LIMIT, "recovery over one second")
    require(row["cpu_ns"] > 0 and row["rss_kib"] > 0, "missing resources")
    require(0 <= row["first_sent_ns"] < row["first_ns"] < row["last_ns"] <= row["eof_ns"],
            "probe timeline")
    last_due = 998 * NS // 1024
    require(row["last_ns"] >= last_due, "short schedule")
    # Lateness.lean. No later reply on the serial probe can predate the first.
    if row["first_ns"] > last_due + LIMIT:
        require(row["missed"] == 999, "first stall alone forces every deadline miss")
    require(0 <= row["lag_p99_ns"] <= row["due_p99_ns"] <= row["max_due_ns"] <= row["last_ns"]
            and 0 < row["service_p99_ns"] <= row["due_p99_ns"]
            and 0 < row["service_p99_ns"] <= row["service_max_ns"] <= row["max_due_ns"]
            and row["first_ns"] <= row["max_due_ns"], "latency clocks")
    require(0 <= row["missed"] <= 999 and (row["missed"] > 0) == (row["max_due_ns"] > LIMIT)
            and (row["missed"] >= 10) == (row["due_p99_ns"] > LIMIT), "missed targets")
    if not slow:
        require(row["missed"] == 0 and "queued" not in row, "control progress")
        return 1
    require(row["queued"] > 0 and row["prefix_bytes"] >= 8, "missing pressure")
    require(row["expiry_from_send_ns"] >= (WRITE_SECONDS - EARLY) * NS
            and row["expiry_from_head_ns"] <= WRITE_SECONDS * (1 + LATE) * NS
            and row["expiry_from_send_ns"] >= row["expiry_from_head_ns"] > row["expiry_from_start_ns"] > 0,
            "write deadline")
    expiry = row["expiry_from_start_ns"]
    if row["first_ns"] > expiry:
        can_block = row["mode"] in ("stream", "tight", "tight_stream") or row.get("pending_bytes") == 0
        require(row["workers"] == 1 and can_block, "new blocked case")
        require(row["pending_tx"] > 0 and row["missed"] > 0 and "still_queued" not in row
                and LIMIT <= row["unreadable_ns"] < expiry - row["first_sent_ns"], "unconfirmed stall")
        return 3
    require(row["missed"] == 0 and row["still_queued"] > 0
            and row["eof_ns"] <= row["verified_ns"] < expiry, "probe missed progress")
    return 2


def replay(rows):
    order = [(r["block"], r["workers"], r["mode"]) for r in rows]
    expected = [(1, *case) for case in CASES] + [(2, *case) for case in reversed(CASES)]
    require(order == expected, "missing or reordered case")
    require(all("pending_bytes" not in row for row in rows), "unexpected reply override")
    return judge(rows)


def judge(rows):
    build = rows[0]["builds"]
    require(re.fullmatch("[0-9a-f]{64}", build["handler_checks"])
            and all(r["builds"] == build for r in rows), "build changed")
    lines = []
    failures = 0
    for i, row in enumerate(rows):
        scenario = check(row)
        violations = scenario == 3
        failures += violations
        lines.extend([f'trace "trial {i}"', f"  from scenario {scenario} seed 0",
                      "  expect violates progress" if violations else "  expect holds"])
        for tick, mark in enumerate(row["events"]):
            require(re.fullmatch("[a-zA-Z]+", mark), "invalid mark")
            lines.append(f"  {mark} {tick}")
    ok, text = judge_text(HERE / "writer_reuse.vigil", "\n".join(lines) + "\n", "ms")
    require(ok and text.count("violates progress (as recorded)") == failures
            and text.count("every property holds") == len(rows) - failures, text)
    return failures


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    rows = load(parser.parse_args().path)
    failures = replay(rows)
    print("block workers mode  first_ms lag_p99_ms send_p99_ms due_p99_ms missed cpu_ms RSS_KiB")
    for r in rows:
        metrics = [r[k] / 1e6 for k in ("first_ns", "lag_p99_ns", "service_p99_ns", "due_p99_ns")]
        print(r["block"], r["workers"], r["mode"], *(f"{v:.3f}" for v in metrics),
              r["missed"], round(r["cpu_ns"] / 1e6, 2), r["rss_kib"])
    if failures:
        raise SystemExit(f"{failures} trials failed progress before writer expiry")
