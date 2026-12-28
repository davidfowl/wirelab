"""Verify the payload, compare leases with Lean and replay the original gates."""
import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess

from ...paced import report as paced
from .leases import SIZES

HERE = Path(__file__).parent


def check_pair(small, large):
    if not small.get("client") or not large.get("client") or small["client"] == large["client"]:
        raise ValueError("expected a different reply checker")

    def servers(pins):
        return {k: v for k, v in pins.items() if k != "client"}

    if servers(small) != servers(large):
        raise ValueError("different servers")


def check_size(row):
    expected = bytes(i % 256 for i in range(1024))
    if row["body_bytes"] != len(expected) or row["body_sha256"] != sha256(expected).hexdigest():
        raise ValueError("different response fixture")


def check_leases(lines, predictions):
    title, *samples, footer = lines
    if (title != "build transport body-B GET rents input-in input-out output-in output-out total-rented-B"
            or footer != "Caught four input clear omissions and two growth clear omissions"):
        raise ValueError("incomplete lease capture")
    expected = product(("stock", "combined"), ("watch", "portable"), SIZES, (1, 2))
    for line, (arm, transport, size, index) in zip(samples, expected, strict=True):
        name, mode, *values = line.split()
        output = 8192 if arm == "stock" else predictions[size]
        rents = 3 if arm == "combined" and output > 256 else 2
        if ((name, mode) != (arm, transport) or list(map(int, values)) != [
                size, index, rents, 8192, 8192, output, output, 8192 + output]):
            raise ValueError(f"lease disagreement for {arm} {transport} {size} GET {index}")
    return len(samples)


def predict():
    result = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Growth.lean"], text=True,
        input="".join(f"{n}\n" for n in SIZES), timeout=90)
    return dict(zip(SIZES, map(int, result.splitlines()), strict=True))


def report(folder, small):
    for name in ("trials.jsonl", "probe.jsonl"):
        with (small / name).open() as before, (folder / name).open() as current:
            check_pair(json.loads(next(before)), json.loads(next(current)))
            for row in map(json.loads, current):
                check_size(row)
    count = check_leases((folder / "leases.txt").read_text().splitlines(), predict())
    print(count, "GETs matched the predicted rental lengths and counts")
    paced.report(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    parser.add_argument("small", nargs="?", type=Path, default=HERE.parent)
    args = parser.parse_args()
    report(args.folder, args.small)
