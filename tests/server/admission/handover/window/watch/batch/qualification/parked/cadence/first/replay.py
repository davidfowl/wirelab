"""Join the native events to TCP ports, then check the untouched burst verdict."""
from pathlib import Path
from statistics import median
import subprocess
import sys

from tests.server.admission.handover.clock.replay import ordered, require
from tests.server.admission.handover.window.watch.replay import read
from .capture import passed, schedule

HERE = Path(__file__).parent
MS = 1_000_000
MODES = {1: "before", 2: "after", 3: "dispatch"}


def decisions(row, samples):
    ports, admitted, first, repeated, dispatched, removed, pauses = {}, {}, {}, {}, {}, [], []
    events = row["events"]
    require(events[0] == ["M", row["mode"]], "native switch")
    for tag, *rest in events[1:]:
        if tag == "P":
            mode, start, end = rest
            require(mode == row["mode"] and end - start >= (30 if mode == 4 else 130) * MS, "pause")
            pauses.append((start, end))
            continue
        place, began, *fields = rest
        key = place, began
        require(0 <= place < 16, "wrong place")
        if tag == "A":
            port, stamp = fields
            require(0 < port < 65536 and port not in admitted and key not in ports, "ambiguous admission")
            ordered([began, stamp])
            ports[key] = port
            admitted[port] = (began, stamp)
            continue
        require(key in ports and ports[key] not in removed, "guest was absent")
        port = ports[key]
        if tag == "R":
            since, moved, due, turn, before, stamp = fields
            ordered([first[port][-1], since, turn, before, stamp])
            require(0 <= moved <= before and 0 < due <= turn and turn - since >= 100 * MS, "retired early")
            removed.append(port)
        elif tag == "D":
            [stamp] = fields
            require(port not in dispatched and stamp >= admitted[port][1], "bad dispatch")
            dispatched[port] = stamp
        else:
            require(tag == "H", "unexpected event")
            number, entered, code, age, poll, end = fields
            require(number in (0, 1) and code in range(1, 9), "unknown reply")
            ordered([admitted[port][1], dispatched.get(port, entered), entered, end])
            if code == 1:
                require(age == poll == 0, "unexpected clock")
            else:
                ordered([entered, age, end])
                samples.append((began, age, code != 2))
                require((age - began >= 100 * MS) == (code != 2), "wrong service age")
                if code >= 5:
                    ordered([age, poll, end])
                else:
                    require(poll == 0, "unexpected queue clock")
            book = first if number == 0 else repeated
            require(port not in book and (number == 0 or port in first), "duplicate or unordered reply")
            book[port] = (code, age, poll, end)
    return admitted, first, repeated, dispatched, removed, pauses


def audit(row, point, samples):
    block, mode, count = point
    require((block, mode) == (row["block"], row["mode"]), "wrong order")
    arrivals, owners = row["arrivals"], row["owners"]
    require(len(owners) == 16 and len(arrivals) == count, "wrong burst")
    admitted, first, repeated, dispatched, removed, pauses = decisions(row, samples)
    old = [p for p, *_ in owners]
    new = [p for p, *_ in arrivals]
    require(list(admitted)[1:] == old + new and set(first) == set(old + new), "admission coverage")
    require(row["closed"] == removed == old[:len(removed)], "wrong retirement")
    require(list(dispatched) == (new if mode in (3, 5) else []), "wrong dispatch")
    last = 1
    for port, start, end in owners:
        ordered([last, start, admitted[port][0], first[port][-1], end])
        require(first[port][0] != 8, "warm close")
        last = end
    require(row["start"] - last >= 300 * MS, "owners not settled")
    last = row["start"]
    announced = []
    finish = row["start"] + row["elapsed_ns"]
    for port, start, sent, end, close in arrivals:
        ordered([last, start, sent, end, finish])
        ordered([start, admitted[port][0], first[port][-1], end])
        require(close is (first[port][0] == 8), "wire disagrees with handover")
        if close:
            announced.append(port)
        last = sent
    require(row["reused"] == [p for p in old + new if p not in removed + announced]
            and set(repeated) == set(row["reused"]), "missing reuse")
    require(all(code != 8 and end > finish for code, _, _, end in repeated.values()), "bad successor")
    require(len(row["pss_kib"]) == 2 and min(row["pss_kib"]) > 0, "missing PSS")
    for field in ("server_ns", "client_ns"):
        require(0 < row[field] <= row["elapsed_ns"], "missing CPU")
    require(len(pauses) == int(mode not in (0, 5)), "pause count")
    if not pauses:
        return
    a, b = new[:2]
    start, stop = pauses[0]
    if mode == 1:
        ordered([row["start"], start, stop, admitted[a][0]])
    else:
        ordered([admitted[a][1], start, stop, admitted[b][0]])
    if mode == 3:
        require(dispatched[a] <= start, "dispatch delayed past pause start")
    if mode in MODES:
        code, age, poll, _ = first[a]
        require(code in (2, 5, 8), "first arrival outside model")
        if code == 5:
            require(count == 2 and admitted[b][0] < age, "unexpected queue result")
        if code == 8:
            require(count == 3 and arrivals[2][2] <= poll < admitted[new[2]][0], "missing queued arrival")
        events = {"A": admitted[a][0], "B": admitted[b][0], "P": stop, "H": age}
        require(len(set(events.values())) == 4, "ambiguous order")
        return MODES[mode], count, "".join(sorted(events, key=events.get)), code == 8


def review(rows):
    samples, traces, failures = [], [], []
    require(len({row["sha256"] for row in rows}) == 1 and len(bytes.fromhex(rows[0]["sha256"])) == 32,
            "changed executable")
    for row, point in zip(rows, schedule(), strict=True):
        if trace := audit(row, point, samples):
            traces.append(trace)
        if not passed(row):
            failures.append(point)
    return samples, traces, failures


def lean(samples):
    args = [f"{a},{b}" for a, b, _ in samples]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "First.lean", *args], text=True)
    require(output.splitlines() == ["eligible" if old else "early" for _, _, old in samples], "Lean disagrees")


def report(path):
    rows = read(path)
    samples, traces, failures = review(rows)
    lean(samples)
    print(path.name, len(samples), "service clock checks", traces)
    for row, point in zip(rows, schedule(), strict=True):
        admitted, first, _, dispatched, _, _ = decisions(row, [])
        p = row["arrivals"][0][0]
        code, age, _, _ = first[p]
        print(point, "code", code, "age ms", (age - admitted[p][0]) / MS if age else None,
              "direct", len(dispatched), "worst ms", max((e - s) / MS for _, s, _, e, _ in row["arrivals"]),
              "server/client ms", row["server_ns"] / MS, row["client_ns"] / MS, "PSS KiB", row["pss_kib"])
    for point in failures:
        print("FAIL", point)
    return int(bool(failures))


def compare(paths):
    all_rows = [r for path in paths for r in read(path)]
    require(len({row["sha256"] for row in all_rows}) == 1, "unmatched executable")
    for block, mode, count in schedule():
        if block != 0:
            continue
        rows = [r for r in all_rows if r["mode"] == mode and len(r["arrivals"]) == count]
        costs = [round(median(r[field] for r in rows) / 1000 / count) for field in ("server_ns", "client_ns")]
        print(mode, count, "median server/client CPU µs per arrival", *costs,
              "settled PSS KiB", median(r["pss_kib"][1] for r in rows))


if __name__ == "__main__":
    paths = [Path(p) for p in sys.argv[1:]] or [HERE / "first.jsonl", HERE / "repeat.jsonl"]
    status = max(report(p) for p in paths)
    compare(paths)
    raise SystemExit(status)
