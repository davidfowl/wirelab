"""Match each request, response and retirement to a single socket lifetime."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

from ....clock.replay import ordered, require
from ..oracle import thresholds
from .capture import cases, schedule
from .streams import normalize

HERE = Path(__file__).parent
MS = 1_000_000


def clients(r):
    starts, initial, checked = r["starts"], r["initial"], r["checked"]
    require(len(starts) == 10 and len(initial) == 8 and len(checked) == 7
            and r["initial_ns"] == initial[1] and r["start_ns"] == starts[9], "client roles")
    order = [t for pair in zip(starts[:8], initial, strict=True) for t in pair]
    if r.get("pause_ms"):
        order.extend([r["pause_start_ns"], r["pause_start_ns"] + r["pause_ms"] * MS])
    ordered([*order, starts[8], r["partial_ns"], r["first_ns"], starts[9],
             r["connected_ns"], r["sent_ns"], r["received_ns"], r["resume_ns"], *checked])
    duration = (r["received_ns"] - starts[9]) / 1e9
    require(duration > 0 and r["duration_ms"] == duration * 1000
            and r["waiter_ok"] is (duration < 1), "waiter verdict")
    returned = "reuse_reply_ns" in r
    if r["delay_ms"]:
        require(r["target_ns"] == initial[1] + r["delay_ms"] * MS, "return target")
        ordered([r["sent_ns"], r["target_ns"], r["reuse_send_ns"]])
        if returned:
            require(r["announced"] is True and "reuse_error" not in r and "end_ns" not in r,
                    "missing announced close")
            ordered([r["reuse_send_ns"], r["reuse_sent_ns"], r["reuse_reply_ns"], r["resume_ns"]])
        else:
            require("reuse_error" in r, "missing return outcome")
            ordered([r["reuse_send_ns"], r["reuse_failed_ns"], r["end_ns"]])
    else:
        require(not any(k.startswith("reuse_") for k in r), "unexpected return")
    if not returned:
        ordered([r["received_ns"], r["end_ns"], r["resume_ns"]])
    require(r["passed"] is (r["waiter_ok"] and (returned or not r["delay_ms"])), "wrong verdict")


def workers(r):
    events = r["events"]
    # Rebuild the active role solely from accepts, releases and slot
    # numbers. A recorded role cannot authenticate its own attribution.
    raw = [f"{ns} {slot} {name} {value}" for ns, slot, _, name, value in events]
    require(normalize(raw, list(range(1, 11))) == events, "wrong event owner")
    peers = {k: [e for e in events if e[2] == k] for k in range(1, 11)}
    slots = {k: rows[0][1] for k, rows in peers.items()}
    require(len({slots[k] for k in range(1, 9)}) == 8 and slots[1] == slots[9]
            and slots[2] == slots[10], "wrong replacement slot")
    returned = "reuse_reply_ns" in r
    idle = {}
    for k, rows in peers.items():
        replies = [0]
        if k == 1 or (k == 2 and returned):
            replies.append(1)
        elif 3 <= k <= 8:
            replies.append(0)
        expected = [("accept", k)]
        for number, close in enumerate(replies, 1):
            expected.extend([("admit", number), ("reply", close)])
        expected.append(("leave", 0))
        io = [(name, value) for _, _, _, name, value in rows
              if name in ("accept", "admit", "reply", "leave")]
        require(io == expected, "wrong request or reply sequence")
        admits = [t for t, _, _, name, _ in rows if name == "admit"]
        # A client can finish reading before the server logs finish_write.
        # Bound handler entry, without ordering those two observations.
        ordered([r["starts"][k-1], rows[0][0], admits[0]])
        if k <= 8:
            ordered([admits[0], r["initial"][k-1]])
        if k == 1:
            ordered([r["partial_ns"], admits[1], r["first_ns"]])
        elif k == 2 and returned:
            ordered([r["reuse_send_ns"], admits[1], r["reuse_reply_ns"]])
        elif 3 <= k <= 8:
            ordered([r["checked"][k-3], admits[1], r["checked"][k-2]])
        elif k == 9:
            ordered([r["resume_ns"], admits[0], r["checked"][0]])
        elif k == 10:
            # admitted() samples connected before calling sendall. A
            # handler can run before the call returns on the client.
            ordered([r["connected_ns"], admits[0], r["received_ns"]])
        if 2 <= k <= 8:
            start = next(i for i, e in enumerate(rows) if e[3] == "reply") + 1
            t, _, _, event, value = rows[start]
            require(event == "idle" and t == value, "missing persistent idle start")
            require(rows[start + 1][3] in ("notice", "admit"), "ambiguous idle interval")
            if k == 2:
                # The returning peer must either leave with its second
                # reply or retire in this interval. It never idles again.
                require(all(e[3] != "idle" for e in rows[start + 1:]), "extra idle on peer 2")
            idle[k] = t
    require(idle[2] < min(idle[k] for k in range(3, 9)), "wrong oldest peer")
    low, high = peers[1][-2][0], peers[1][-1][0]
    # A worker may only record its idle start after another worker's
    # handover. Require all seven by the first choice or returning GET.
    ordered([idle[2], low, high, peers[9][0][0], peers[2][-1][0],
             peers[10][0][0], r["received_ns"]])
    selected = [e for e in events if e[3] in ("notice", "select", "probe", "retire", "rescued")]
    if returned:
        ordered([max(idle.values()), next(e[0] for e in peers[2] if e[3:] == ["admit", 2])])
        require(not selected, "unexpected final read")
        return []
    require([e[3] for e in selected] == ["notice", "select", "probe", "retire"]
            and selected == peers[2][-5:-1], "wrong retirement owner or sequence")
    first, second, before, after = selected
    ordered([max(idle.values()), first[0]])
    require(first[4] == second[4] and before[4] == after[4] == idle[2], "changed move or interval")
    ordered([low, first[4], high])
    ordered([r["start_ns"], first[0], second[0], before[0], after[0], peers[2][-1][0]])
    return [(idle[2], t, moved) for t, _, _, _, moved in (first, second)]


def records(directory, name):
    path = directory / (name + ".jsonl")
    with (path.open() if path.exists() else gzip.open(path.with_suffix(".jsonl.gz"), "rt")) as stream:
        return list(map(json.loads, stream))


def replay(directory=HERE):
    samples, policies, rows, hashes, cpus = [], [], [], {}, set()
    for name in ("identity", "shifted"):
        for run, point in zip(records(directory, name), schedule(), strict=True):
            block, _, policy, kind = point
            cpus.add(run["cpu"])
            require(tuple(run[k] for k in ("block", "busy", "policy", "kind")) == point, "launch order")
            digest = run["sha256"]
            require(len(digest) == 64 and int(digest, 16) >= 0
                    and hashes.setdefault((policy, kind), digest) == digest, "changed binary")
            require(all(run[k] > 0 for k in ("elapsed_ns", "server_ns", "peak_kib")), "missing costs")
            last = 0
            for r, (delay, pause) in zip(run["waves"], cases(block, name == "shifted"), strict=True):
                require("error" not in r and r["delay_ms"] == delay and r.get("pause_ms", 0) == pause
                        and ("events" in r) == (kind == "probe"), "wave schedule")
                clients(r)
                require(last < r["starts"][0], "overlapping waves")
                last = r["checked"][-1]
                if kind == "probe":
                    checks = workers(r)
                    samples.extend(checks)
                    policies.extend([policy] * len(checks))
                    last = max(last, max(e[0] for e in r["events"]))
                rows.append((name, policy, r))
    require(len(cpus) == 1, "CPU changed")
    require(len(set(hashes.values())) == 4, "expected four builds")
    for (mine, now, _), limits, policy in zip(samples, thresholds(samples), policies, strict=True):
        require(now - mine >= limits[int(policy == "gap")], "premature selection")
    return rows, len(samples)


if __name__ == "__main__":
    rows, count = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    print(len(rows), "waves,", count, "checked selections")
    print(Counter((name, policy, r["delay_ms"], r.get("pause_ms", 0), r["passed"])
                  for name, policy, r in rows))
