"""Match both adapter modes, the blocked pool and the original cold verdicts."""
import argparse
from collections import Counter
from pathlib import Path
import subprocess

from ..active_return import replay as gate
from ..report import require
from . import probe

HERE = Path(__file__).parent
PINS = dict(
    both="dd51c96d172ddad99b369e2fa9a51697c63e3018a7f9d90e0eaca6d47df463da",
    hot="a7288ca4086efc5336e3822f11d5720ac46df4820608ab66adbd313a898cc04d",
    hold="a2773f6038cf7363d56024c47149bf49d045dea047db6c6f99d922ac1b118186",
)


def code(events):
    return [2 * slot + int(timeout == 500)
            for slot, timeout, _ in (event for event in events if len(event) == 3)]


def storage(rows, pins):
    encoded = []
    for row, arm in zip(rows, probe.ARMS, strict=True):
        counts = probe.check(row, arm, pins[arm])
        calls = Counter()
        for events in row["workers"]:
            encoded.append([int(arm == "hot"), *code(events)])
            calls.update(tuple(e) for e in events if len(e) == 2)
        print(arm, "stop ms", row["stop_ns"] / 1e6, "expiries", counts, dict(calls))
    # Also require the formal checker to notice switching back after
    # an expiry and changing buffer identity in the stack control.
    invalid = [[1, 0, 3, 0], [0, 0, 3]]
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Record.lean",
         *(",".join(map(str, case)) for case in encoded + invalid)], text=True, timeout=90)
    require(output.splitlines() == ["true"] * len(encoded) + ["false"] * len(invalid), "Lean storage")


def verify(folder):
    first, = gate.cold.records(folder / "first.jsonl")
    pins = first["hashes"]
    if folder.resolve() == HERE.resolve():
        require(pins == PINS, "archive digests")
    results = gate.verify(folder)
    gate.grants(folder, {"both": pins["both"]})
    storage(gate.cold.records(folder / "storage.jsonl"), pins)
    for stage, trials in zip(("first", "review"), results, strict=True):
        scans = iter(gate.cold.records(folder / stage / "quiet.jsonl"))
        for trial in trials:
            groups = [next(scans)["groups"] for _ in trial["first_reads"]]
            trial["huge"] = [sum(g["AnonHugePages"] for g in cut.values()) for cut in groups]
            trial["plain"] = [cut["nh"]["Rss"] for cut in groups]
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    orders = verify(parser.parse_args().folder)
    failures = 0
    for rows in orders:
        print(*rows[0])
        for result in rows:
            print(*result.values())
            failures += bool(result["misses"] or result["over"])
    print("Replay complete.", failures, "of", sum(map(len, orders)), "starts missed")
    raise SystemExit(int(failures > 0))
