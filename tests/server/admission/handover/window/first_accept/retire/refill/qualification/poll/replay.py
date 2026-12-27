"""Verify the original socket checks and each diagnostic wait separately."""
from pathlib import Path
import subprocess
import sys

from ...replay import MS, read, require, verify
from .capture import order, WINDOW

HERE = Path(__file__).parent
GRACE = 50 * MS
BUILDS = {
    "fresh_hold": "ec6411543bda97ae5999f0ff485aa1919f99d2225e0e7209c283af80ee900621",
    "early_hold": "16a3e07d0cb9c206d793e7776f7feae310a5beda59a07a7c688ce396ee26f512",
    "early": "8258be2d3756cc3d79472e4aeb895ed1c4471caaa889fe1d44ccff9ecb086256",
    "fresh": "ed61d9865b5faeaf9d55612a3f59db6baffbd95f862ce6878826906334b84ee6",
    "fresh_hold_trace": "486b785b064da3244746d26e448c6c788ef960d0427bf3d8e2e604ec4e3987fb",
    "early_hold_trace": "c545f1e240dc6514fac6500ac68e9438e8a6067bc720c0c955cbe53227e7f045",
    "fresh_trace": "ea2f6f24c0c7a285b87433191d64cd5bc3c3107985a4220298ce8400ab4307a2",
    "early_trace": "8b2dba0eba9063ce9432b8d804dcafa49856750c3b7711d4f8d6d9815c1d6500",
}


def prove(waits):
    data = "".join(" ".join(map(str, point)) + "\n" for point in waits)
    lines = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Wait.lean"],
                                    input=data, text=True, timeout=90).splitlines()
    for point, answer in zip(waits, lines, strict=True):
        scan, sample, due, delay, entered = point
        saved = max(0, due - scan) - delay
        require(answer == f"{saved} {max(entered, due + entered - sample)}", "Lean disagrees")


def trace(row, waits):
    name = row["policy"]
    events = row["events"]
    require(all(e[0] in {"A", "W", "N", "P", "T", "R"} for e in events), "unknown event")
    accepts = [e[1:] for e in events if e[0] == "A"]
    require([a[2] for a in accepts] == list(range(-1, 16)), "wrong connection identity")
    workers = {}
    polls = {}
    last = 0
    for tag, *fields in events:
        if tag == "W":
            place, began, worker = fields
            require((place, began) not in workers and worker >= began, "duplicate or early worker")
            workers[place, began] = worker
        if tag == "P":
            scan, sample, due, delay, entered, woke = fields
            require(last < scan <= sample <= entered <= woke and delay == max(0, due - sample),
                    "invalid poll")
            require((scan == sample) == name.startswith("early"), "wrong sample")
            last = woke
            waits.append(fields[:-1])
            polls[scan] = fields
    require(len(workers) == 17 and set(workers) == {(p, b) for p, b, _, _ in accepts}, "worker identity")
    owners = {(p, b) for p, b, _, _ in accepts[1:9]}
    require({p for p, _ in owners} == set(range(8)), "wrong incumbents")
    actions = [e for e in events if e[0] in ("N", "T", "R")]
    require([e[0] for e in actions] == ["N", "T", "R"] * 8, "missing turn")
    previous = None
    require(len(polls) >= 16, "missing poll")
    for i, (place, began, _, took) in enumerate(accepts[9:]):
        (_, notice, moved), (_, turn, share), (_, slot, owner, check, released) = actions[3*i:3*i+3]
        require(moved == 0 and share == 1 and notice in polls and turn in polls, "incomplete turn")
        _, sample, due, delay, entered, woke = polls[notice]
        require(due == notice + GRACE and max(due, woke) <= turn, "missing grace")
        if "_hold" in name:
            require(entered - notice >= 35 * MS, "hold unobserved")
        if previous is not None:
            require(notice >= previous + GRACE and notice >= polls[prior_turn][5], "early following scan")
        require(slot == place and (slot, owner) in owners, "wrong incumbent")
        owners.remove((slot, owner))
        require(turn <= check <= released <= took <= began <= polls[turn][4], "wrong vacancy")
        previous, prior_turn = began, turn
        worker = workers[place, began]
        start, _, end = [row["start"] + t for t in row["stamps"][i]]
        require(start <= took <= began <= worker <= end, "reply clocks")
        yield (notice - start, delay, turn - due, began - start, worker - began, end - worker)


def review(folder):
    failures, waits = [], []
    for series in ("first", "reverse"):
        for row, name in zip(read(folder / f"{series}.jsonl"), order(series == "reverse"), strict=True):
            require("error" not in row and row["sha256"] == BUILDS[name], "failed setup or wrong binary")
            missed = verify(row, (0, 8, 8, "whole", name), BUILDS.copy())
            worst = max(end - start for start, _, end in row["stamps"])
            print(series, name, "send ms", round(row["stamps"][-1][1]/MS, 3),
                  "worst ms", round(worst/MS, 3), "late", [i+1 for i in missed],
                  "CPU ms", round(row["server_ns"]/MS, 3), round(row["client_ns"]/MS, 3))
            if name.endswith("_trace"):
                turns = list(trace(row, waits))
                for i, numbers in enumerate(turns):
                    print("  ", i+1, *(round(x/MS, 3) for x in numbers))
                    if i in missed:
                        failures.append((series, name, i+1, "by accept" if numbers[3] >= WINDOW
                                         else "by worker" if numbers[3]+numbers[4] >= WINDOW else "by receipt"))
            else:
                require(not row["events"], "unexpected instrumentation")
                failures.extend((series, name, i+1, "by receipt") for i in missed)
    prove(waits)
    print(len(waits), "finite waits checked")
    return failures


if __name__ == "__main__":
    failures = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for item in failures:
        print("FAIL", *item)
    sys.exit(int(bool(failures)))
