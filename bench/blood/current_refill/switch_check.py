"""Check both routes back to the oldest peer. Preserve all trial outcomes."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path

import subprocess

from tests.server.admission.handover.clock.replay import ordered
from .notice import RENEW
from .switch_build import MARKED, PLAIN
from .switch_wave import LIMIT, MS, require, run, verdict

PINS = {**MARKED, **RENEW, **PLAIN}


def order(reverse):
    arms = list(PINS)
    if reverse:
        arms.reverse()
    for swap in (True, False):
        for name in arms:
            yield name, swap


def capture(folder, path, reverse):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0 and 1")
    with path.open("x") as stream:
        for name, swap in order(reverse):
            app = folder / name
            require(sha256(app.read_bytes()).hexdigest() == PINS[name], "wrong executable")
            row = run(app, swap, marked=name in MARKED)
            print(json.dumps(dict(name=name, **row)), file=stream, flush=True)


def observation(row):
    n, r, last = row["marks"]
    require(all(len(mark) == 7 and all(type(v) is int and v >= 0 for v in mark[1:])
                for mark in (n, r, last)), "bad observation")
    require(n[0] == "N" and r[0] == "R" and last[1:] == r[1:], "notice sequence")
    require(n[2:4] == r[2:4] and min(n[2:4]) > 0, "different handover")
    ordered([row["starts"][1], n[5], row["starts"][2], n[2], n[1], r[1], row["received_ns"]])
    require(n[4] < 8 and r[4] < 8 and n[6] == 1 and r[1] - n[1] >= 50 * MS, "grace")
    if row["swap"]:
        ordered([n[1], row["noticed_ns"], row["prefix_send_ns"], row["prefix_sent_ns"], r[1]])
        ordered([row["starts"][2], r[5], row["starts"][3], r[2]])
        require(n[4] != r[4] and n[5] < r[5] and r[6] == 2, "missing switch")
        require(925 * MS <= r[1] - r[5] < 950 * MS, "outside disputed interval")
    else:
        require(n[4:] == r[4:], "quiet peer changed")
    restart = row["swap"] and row["name"] == "identity"
    require(last[0] == ("N" if restart else "C"), "wrong decision")
    return (n[1], r[1], *n[4:6], *r[4:6])


def validate(row):
    starts, initial = row["starts"], row["initial"]
    require(len(starts) == 10 and len(initial) == 8 and starts[-1] == row["start_ns"], "clients")
    ordered([x for pair in zip(starts[:8], initial) for x in pair] + [
        starts[8], row["partial_ns"], row["first_ns"], starts[9],
        row["connected_ns"], row["sent_ns"], row["received_ns"]])
    seconds = (row["received_ns"] - starts[9]) / 1e9
    require(row["duration_ms"] == seconds * 1000 and row["waiter_ok"] is (seconds < LIMIT), "waiter")
    require(row["checked"] == len(row["checks_ns"]) == 7, "follow-ups")
    ordered([row["received_ns"], *row["checks_ns"]])
    if row["swap"]:
        require(row["target_ns"] == initial[2] + 950 * MS, "B target")
        ordered([row["first_ns"], row["prefix_send_ns"], row["prefix_sent_ns"], row["checks_ns"][0]])
        if not row["marked"]:
            require(row["prefix_target_ns"] == initial[1] + 940 * MS <= row["prefix_send_ns"], "A target")
        attempt = [row["target_ns"], row["reuse_send_ns"]]
        if "reuse_error" in row:
            require("reuse_reply_ns" not in row and "announced" not in row, "reply after failure")
            if "reuse_sent_ns" in row:
                attempt.append(row["reuse_sent_ns"])
            attempt.append(row["reuse_failed_ns"])
        else:
            require("reuse_failed_ns" not in row and type(row["announced"]) is bool, "reply outcome")
            attempt.extend([row["reuse_sent_ns"], row["reuse_reply_ns"]])
        ordered([*attempt, *row["checks_ns"]])
    else:
        ordered([row["received_ns"], row["eof_ns"], *row["checks_ns"]])
    require(row["passed"] is verdict(row), "wrong verdict")
    if row["marked"]:
        return observation(row)
    require(row["marks"] == [], "unexpected marks")


def compare(samples):
    # Real substitutions change both fields. Exercise each independently too.
    samples = [*samples, (1, 50000001, 2, 3, 2, 4), (1, 50000001, 2, 3, 4, 3)]
    args = [",".join(map(str, s)) for s in samples]
    lean = Path(__file__).with_name("Switch.lean")
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", lean, *args], text=True)
    expected = [(first if (a, b) == (c, d) else second) + 50 * MS
                for first, second, a, b, c, d in samples]
    require(list(map(int, result.splitlines())) == expected, "Lean grace disagreement")


def replay(path, reverse):
    misses = 0
    samples = []
    with path.open() as stream:
        for line, (name, swap) in zip(stream, order(reverse), strict=True):
            row = json.loads(line)
            require((row["name"], row["swap"], row["marked"], row["sha256"]) ==
                    (name, swap, name in MARKED, PINS[name]), "wrong case")
            print(name, swap, row.get("duration_ms"), row["checked"], row.get("failure"),
                  row.get("reuse_error"), row["marks"], row["passed"])
            if sample := validate(row):
                samples.append(sample)
            misses += not row["passed"]
    compare(samples)
    return int(misses > 0)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.capture.resolve(), args.file, args.reverse)
    raise SystemExit(replay(args.file, args.reverse))
