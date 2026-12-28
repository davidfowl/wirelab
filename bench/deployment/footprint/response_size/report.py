"""Replay the paced decisions or extract the matching factory measurements."""
import csv
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..first_fill.writer.reconnect.frames.scratch.native import report as paced

HERE = Path(__file__).parent


def factories(pair, output):
    # Keep the three measured iterations. No build paths or machine identifiers.
    with (pair / "trials.jsonl").open() as stream:
        pins = json.loads(next(stream))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["arm", "method", "bytes_per_op", "ns_1", "ns_2", "ns_3", "library_sha256"])
    for arm in ("stock", "scratch"):
        root = output / arm
        digest = sha256((root / "Http11.dll").read_bytes()).hexdigest()
        if digest != pins[arm + "/jit/Http11.dll"]:
            raise ValueError("different library from socket capture")
        folder = root / "BenchmarkDotNet.Artifacts/results"
        path, = folder.glob("Responses-report-full-compressed.json")
        cases = json.loads(path.read_text(encoding="utf-8-sig"))["Benchmarks"]
        if sorted(c["Method"] for c in cases) != ["Memory", "Stream", "Text", "Write"]:
            raise ValueError("incomplete factory run")
        for case in cases:
            a, b, c = case["Statistics"]["OriginalValues"]
            size = case["Memory"]["BytesAllocatedPerOperation"]
            writer.writerow([arm, case["Method"], size, a, b, c, digest])


if __name__ == "__main__":
    if len(sys.argv) == 3:
        factories(Path(sys.argv[1]), Path(sys.argv[2]))
    elif len(sys.argv) == 1:
        with patch.object(paced, "HERE", HERE):
            paced.report()
        # Pair the tail measurements by round just as for the CPU decision.
        _, rows = paced.turnover.base.read(HERE / "trials.jsonl")
        measures = {(row["batch"], row["server"]): paced.paired.metrics(row)
                    for row in rows if row["server"] in paced.ARMS}
        for key in ("client", "dispatch", "exchange", "scheduled"):
            changes = []
            for batch in range(1, 7):
                stock, candidate, repeat = [measures[batch, arm][key] for arm in paced.ARMS]
                changes.append(100 * (2 * candidate / (stock + repeat) - 1))
            print(key, "paired %", [round(v, 2) for v in changes], "median", round(median(changes), 2))
    else:
        sys.exit("expected no arguments for replay or pair and factory output directories")
