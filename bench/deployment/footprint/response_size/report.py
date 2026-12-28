"""Replay the paced decisions or extract the matching factory measurements."""
import csv
from hashlib import sha256
import json
from pathlib import Path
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
    else:
        sys.exit("expected no arguments for replay or pair and factory output directories")
