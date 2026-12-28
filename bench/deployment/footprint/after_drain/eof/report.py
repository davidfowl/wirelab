"""Validate the counters and ask Vigil to classify both directions of close."""
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from .capture import ARMS, GROUPS, LATE, PEERS, WAVES, pins, require

HERE = Path(__file__).parent
MODEL = Path("vigil/models/drain_eof.vigil")


def validate(row):
    arm = row["arm"]
    require(arm in ARMS and set(row["half"]) == {"client", "server"}, "close cases")
    for side, sample in row["half"].items():
        confirmed = side == "client"
        skip = arm == "mutant" or (arm == "skip" and confirmed)
        expected = ["ready"] + (["eof"] if confirmed else []) + ["fin", "skip" if skip else "drain"]
        require(sample["confirmed"] == int(confirmed), "EOF count")
        require(sample["marks"] == expected, "socket observations")
        require((sample["skipped"], sample["drained"]) == (int(skip), int(not skip)), "decision")
        require(sample["setup"] == 0 if skip else sample["setup"] > 0, "drain setup")
        require(sample["discarded"] == (0 if skip or confirmed else len(LATE)), "late input")
    require(len(row["groups"]) == (0 if arm == "mutant" else GROUPS), "group count")
    for g in row["groups"]:
        require(g["checked"] == WAVES * PEERS and g["final"] == PEERS, "replies")
        require(g["confirmed"] == PEERS, "missing pre-FIN EOF")
        require(g["discarded"] == 0 and g["skipped"] + g["drained"] == PEERS, "disconnect count")
        if arm == "skip":
            require(g["skipped"] == PEERS and g["setup"] == 0, "redundant drain")
        else:
            require(g["drained"] == PEERS and g["setup"] > 0, "stock control")


def render(rows):
    lines = []
    for row in rows:
        arm = row["arm"]
        for side, sample in row["half"].items():
            if side == "client":
                scenario, expect = (4, "violates avoid_redundant") if arm == "stock" else (1, "holds")
            else:
                scenario, expect = (3, "violates required_drain") if arm == "mutant" else (2, "holds")
            lines.extend([f'trace "{arm} {side} first"', f"  from scenario {scenario} seed 0",
                          f"  expect {expect}"])
            lines.extend(f"  {mark}(1) {i}" for i, mark in enumerate(sample["marks"]))
    return "\n".join(lines) + "\n"


def report(path, root=None):
    with path.open() as log:
        artifacts = json.loads(next(log))
        rows = list(map(json.loads, log))
    expected = {f"{arm}/{file}" for arm in ARMS for file in ("Store.dll", "Http11.dll")}
    require(artifacts.keys() == expected | {"client"} and all(
        re.fullmatch("[0-9a-f]{64}", h) for h in artifacts.values()), "build manifest")
    require(len({artifacts[f"{a}/Store.dll"] for a in ARMS}) == 1
            and len({artifacts[f"{a}/Http11.dll"] for a in ARMS}) == 3, "build separation")
    if root:
        require(artifacts == pins(root), "build changed")
    if path == HERE / "trials.jsonl":
        with (HERE.parents[1] / "budget26/factors/trials.jsonl").open() as log:
            require(artifacts["client"] == json.loads(next(log))["client"], "driver")
    require(tuple(r["arm"] for r in rows) == ARMS, "build order")
    for row in rows:
        validate(row)
        for i, g in enumerate(row["groups"], 1):
            print(row["arm"], i, "setup B/close", g["setup"] / PEERS, "skips", g["skipped"])
    with TemporaryDirectory() as work:
        trace = Path(work) / "close.trace"
        trace.write_text(render(rows))
        verdict = subprocess.check_output(["vigil/bin/vigil", "judge", MODEL, trace, "--unit", "ms"],
                                          text=True, timeout=90)
        require(sum(line.startswith("ok   ") for line in verdict.splitlines()) == 2 * len(rows)
                and "not judged" not in verdict, "trace coverage")
        print(verdict, end="")


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE / "trials.jsonl",
           Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None)
