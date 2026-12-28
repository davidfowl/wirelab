"""Compute necessary concurrency for the recorded burst, preserving late clients."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from .calls import BALANCED
from .full import require, sockets

HERE = Path(__file__).parent
RATTLE = "8447a6c0079a34598c18f4b9b8db7aa25fe373a2"
CAPTURE = "ecc9c59b53b30eb82ed254b988fe914277d2103848be339fedb304f4f3749923"
NS = 1_000_000_000


def bounds(spread, grace, drain):
    require(0 <= spread < NS and grace >= 0 and drain >= 0, "unexpected clocks")
    result = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Burst.lean",
         "65", str(spread), str(grace), str(drain)], text=True)
    lanes = list(map(int, result.split()))
    window = NS + spread
    for n, duration in zip(lanes, [drain, drain + grace], strict=True):
        require((n-1)*window < duration*65 <= n*window, "wrong lower bound")
    return lanes


def measure(row):
    require((row["waiting"], row["slots"], row["reused"]) == (65, 512, 512)
            and row["closed"] == list(range(65)), "identity or reuse")
    stamps = row["stamps"]
    require(len(stamps) == 65 and all(0 < a < b < c for a, b, c in stamps), "bad timestamps")
    durations = [c-a for a, _, c in stamps]
    misses = sum(t >= NS for t in durations)
    try:
        sockets(row, 512, 65)
    except ValueError as error:
        if str(error) != "admission deadline" or not misses:
            raise
    else:
        require(not misses, "lost deadline failure")
    return stamps[-1][0] - stamps[0][0], misses, max(durations)


def replay(tree):
    def source(path):
        return subprocess.check_output(["git", "-C", tree, "show", RATTLE + ":" + path])

    def millis(module, name):
        text = source(f"src/rattle/src/{module}.rs").decode()
        value, = re.findall(r"const " + name + r"_MILLIS: u64 = ([0-9]+);", text)
        return int(value) * 1_000_000

    data = source("bench/scale/rattle_watches/retain-burst.jsonl")
    require(sha256(data).hexdigest() == CAPTURE, "wrong Rattle burst")
    rattle = json.loads(data)
    require(rattle["arm"] == "four", "different configuration")
    grace, drain = millis("room", "GRACE"), millis("phase", "DRAIN")
    rows = (HERE / "balanced-full.jsonl").read_text().splitlines()
    blood, = [row for row in map(json.loads, rows) if (row["count"], row["waiting"]) == (4, 65)]
    require(blood["sha256"] == BALANCED, "wrong Blood build")
    spread, missed, last = measure(rattle)
    require((spread, missed, last) == (16_241_097, 52, 4_961_110_564), "changed Rattle outcome")
    print("Rattle start spread, misses, worst ns", spread, missed, last)
    print("Blood start spread, misses, worst ns", *measure(blood))
    lanes = bounds(spread, grace, drain)
    require(lanes == [7, 10], "unexpected bound")
    print("minimum concurrent drains, combined reservations", *lanes)
    return int(bool(missed or measure(blood)[1]))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="checkout with the pinned Rattle experiment")
    raise SystemExit(replay(parser.parse_args().tree))
