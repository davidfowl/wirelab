"""Check admission timing and client outcomes independently of the workload verdict."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

from ..check import violation

HERE = Path(__file__).parent


def require(ok, why):
    if not ok:
        raise ValueError(why)


def ordered(stamps):
    require(all(type(x) is int and x > 0 for x in stamps) and stamps == sorted(stamps),
            "missing or unordered clock")


def client_history(peer):
    events = peer["client"]
    ordered([x[1] for x in events])
    names = [x[0] for x in events]
    require(names and names[0] == "connect", "missing connect")
    before = {"send": ("connect", "wake"), "queued": ("send",), "reply": ("queued",),
              "announced": ("queued",), "sleep": ("reply",), "wake": ("sleep",),
              "lost": ("send", "queued"), "noticed": ("wake",)}
    for a, b in zip(names, names[1:]):
        require(a in before.get(b, ()), "invalid client sequence")
    for event in events:
        if event[0] == "sleep":
            require(len(event) == 3 and (event[2] == 30_000_000 or 100_000_000 <= event[2] <= 400_000_000),
                    "invalid requested delay")
        else:
            require(len(event) == 2, "client fields")
    last = "lost_new" if names[-1] == "lost" and names.count("send") == 1 else names[-1]
    require(last == peer["outcome"], "wrong client outcome")
    return [x[1] for x in events if x[0] == "send"]


def explain(peer, decisions):
    sends = client_history(peer)
    client, worker = peer["client"], peer["worker"]
    if not worker:
        return "no worker trace"
    ordered([x[1] for x in worker])
    require(worker[0][0] == "accept" and 0 <= worker[0][2] < 8 and
            worker[0][1] >= client[0][1], "wrong accept")
    admitted = [x for x in worker if x[0] == "admit"]
    replied = [x for x in worker if x[0] == "reply"]
    received = [x for x in client if x[0] in ("reply", "announced")]
    require(max(len(replied), len(received)) <= len(admitted) <= len(sends), "request count")
    for i, (_, t, number) in enumerate(admitted):
        require(number == i + 1 and sends[i] <= t, "wrong admission")
        # A peer can receive bytes before finish_write returns to the worker.
        if i < len(received):
            require(t <= received[i][1], "client reply before handler")
        if i < len(replied):
            require(t <= replied[i][1], "write before handler")
    names = [x[0] for x in worker]
    following = {"accept": ("idle", "admit", "leave"), "idle": ("admit", "notice", "leave"),
                 "admit": ("reply", "leave"), "reply": ("admit", "idle", "leave"),
                 "notice": ("select",), "select": ("probe",), "probe": ("retire", "rescued"),
                 "rescued": ("admit", "leave"), "retire": ("leave",)}
    for a, b in zip(names, names[1:]):
        require(b in following.get(a, ()), "invalid worker sequence")
    require(all(x[2] in (0, 1) for x in replied), "invalid close flag")
    if "notice" not in names:
        return "no retirement trace"
    for i, name in enumerate(names):
        if name != "notice":
            continue
        require(i + 3 < len(names)
                and names[i+3] in ("retire", "rescued"), "invalid final read")
        idle, notice, select, probe, end = worker[i-1:i+4]
        require(idle[1] == idle[2] == probe[2], "different idle interval")
        for event in notice, select:
            decisions.append((idle[1], *event[1:]))
        if end[0] == "retire":
            require(end[2] == idle[1] and names[i+4:] in ([], ["leave"]), "work after retirement")
    if "retire" not in names:
        return "final read returned data or EOF"
    require(len(admitted) == len(replied) == sum(x[0] == "reply" for x in client)
            and all(x[2] == 0 for x in replied), "unmatched handler or announced close")
    if peer["outcome"] == "noticed":
        require(client[-1][1] >= end[1], "EOF before final read")
        return "EOF before send"
    if peer["outcome"] not in ("lost", "lost_new"):
        return "no follow-up attempted"
    if sends[-1] > end[1]:
        return "attempt after empty read"
    if sends[-1] < probe[1]:
        return "attempt before final read"
    return "attempt overlaps final read"


def check_times(decisions, trial=False):
    if decisions:
        # Use the operands the worker actually read. Never substitute a
        # later move stamp or the time the logging thread printed a line.
        checked = subprocess.run(["lean", "-DwarningAsError=true", "--run", str(HERE / "Timing.lean"),
                                  *(["--", "--trial"] if trial else []),
                                  *(str(x) for row in decisions for x in row)],
                                 capture_output=True, text=True, timeout=60)
        require(checked.returncode == 0, "invalid selection timing: " + checked.stderr[:160])
        limits = list(map(int, checked.stdout.splitlines()))
        require(len(limits) == len(decisions), "missing Lean result")
        return limits
    return []


def audit(row, decisions):
    result, counts = row["result"], Counter(row["endings"])
    require((result["clients"], result["slow"], result["seed"]) == (16, .05, 1), "wrong workload")
    require(sum(counts.values()) == row["connections"] and all(type(n) is int and n >= 0
            for n in counts.values()), "connection count")
    # The workload can cancel a pending task one second after the deadline.
    require(set(counts) <= {"connect", "send", "queued", "reply", "announced", "sleep", "wake",
                            "noticed", "lost", "lost_new"}, "unknown connection outcome")
    replies = counts["announced"]
    observed = Counter()
    seen = set()
    reasons = Counter()
    for peer in row["selected"]:
        number = peer["number"]
        require(0 <= number < row["connections"] and number not in seen, "duplicate or unknown client")
        seen.add(number)
        observed[peer["outcome"]] += 1
        reasons[explain(peer, decisions)] += 1
        replies += sum(x[0] == "reply" for x in peer["client"])
    require(result["replies"] >= replies, "fewer replies than observed")
    require(observed <= counts and counts["announced"] == result["announced"], "inconsistent outcomes")
    for key in ("noticed", "lost_new", "lost"):
        require(observed[key] == counts[key] == result[key], "missing client failure")
    return reasons


def timing(decisions):
    limits = check_times(decisions)
    trial = check_times(decisions, trial=True)
    blocked = sum(now - idle < threshold
                  for (idle, now, _), threshold in zip(decisions, trial, strict=True))
    return dict(limits_ns=dict(Counter(limits)), rejected_by_trial=blocked)


def series(rows, blocks, loads):
    order = [(block, job, build) for block in range(blocks)
             for job in (loads if block % 2 == 0 else loads[::-1])
             for build in (("old", "new") if block % 2 == 0 else ("new", "old"))]
    require(len(rows) == len(order), "incomplete series")
    decisions, builds, results, reasons = [], {}, Counter(), Counter()
    for row, point in zip(rows, order, strict=True):
        require((row["block"], row["jobs"], row["build"]) == point, "trial order")
        require(builds.setdefault(row["build"], row["sha256"]) == row["sha256"], "build changed")
        require("join_error" not in row, "unmatched trace")
        reasons.update(audit(row, decisions))
        results[violation("crowded", row["result"]) or "pass"] += 1
    require(len(set(builds.values())) == 2, "not two builds")
    return dict(results=dict(results), reasons=dict(reasons), **timing(decisions))


def controls(rows):
    decisions = []
    order = [("old", "noticed"), ("old", "lost"), ("new", "lost"), ("new", "noticed")]
    for row, (build, mode) in zip(rows, order, strict=True):
        require((row["build"], row["mode"]) == (build, mode) and "error" not in row, "control failed")
        peer = row["selected"]
        reason = explain(peer, decisions)
        expected = "EOF before send" if mode == "noticed" else "attempt after empty read"
        require(reason == expected and peer["outcome"] == mode, "wrong control effect")
        [pause] = [e for e in peer["client"] if e[0] == "sleep"]
        [wake] = [e for e in peer["client"] if e[0] == "wake"]
        [retire] = [e for e in peer["worker"] if e[0] == "retire"]
        require(pause[2] == 350_000_000 and pause[1] <= retire[1] <= row["waiter_reply"] <= wake[1],
                "wrong waiter window")
    return timing(decisions)


def read(path):
    return list(map(json.loads, path.read_text().splitlines()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--blocks", type=int, required=True)
    parser.add_argument("--jobs", nargs="+", type=int, default=[0, 1])
    args = parser.parse_args()
    summary = series(read(args.path), args.blocks, args.jobs)
    print(summary)
    raise SystemExit(int(set(summary["results"]) != {"pass"}))
