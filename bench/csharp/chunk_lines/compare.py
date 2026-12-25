"""Swap Http11.dll under a single Release probe. Write raw samples on stdout."""
import argparse
import csv
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile

WORK = [(0, 0), (1, 0), (128, 0), (1, 4096)]


def run(probe, before, after):
    if before == after:
        raise ValueError("expected different library images")
    writer = None
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        for ext in (".dll", ".runtimeconfig.json", ".deps.json"):
            name = "AllocationProbe" + ext
            (base / name).write_bytes((probe / name).read_bytes())
        for trial in range(1, 5):
            order = [("before", before), ("after", after)]
            if trial % 2 == 0:
                order.reverse()
            for label, binary in order:
                (base / "Http11.dll").write_bytes(binary)
                output = subprocess.check_output(
                    ["dotnet", str(base / "AllocationProbe.dll"), "--chunk-lines"],
                    env=dict(os.environ, DOTNET_TieredCompilation="0"), text=True, timeout=120)
                rows = list(csv.DictReader(io.StringIO(output)))
                if [(int(r["chunks"]), int(r["extension_bytes"])) for r in rows] != WORK:
                    raise ValueError("incomplete workloads")
                for row in rows:
                    if min(int(row[k]) for k in ("requests", "managed_bytes", "cpu_ticks", "wall_ticks")) <= 0:
                        raise ValueError("invalid counter")
                    sample = dict(trial=trial, build=label, **row)
                    if writer is None:
                        writer = csv.DictWriter(sys.stdout, fieldnames=list(sample), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(sample)
                sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    run(Path(__file__).resolve().parents[1] / "bin/Release/net11.0",
        args.before.read_bytes(), args.after.read_bytes())
