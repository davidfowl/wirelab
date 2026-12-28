"""Run the same two-order JIT census with a shared readiness await."""
import argparse
import json
import os
from pathlib import Path
import resource

from ..heap import capture, report
from .edit import edit

HERE = Path(__file__).parent
COMMON_FILL = 120  # Shallow bytes on the measured JIT.


def replay(root):
    rows = [json.loads(line) for line in ((root or HERE) / "frames.jsonl").read_text().splitlines()]
    misses = report.replay(rows, root, "common", COMMON_FILL)
    print(sum(row["checked"] for row in rows), "GETs checked")
    print("batch arm width Fill_bytes frame_bytes direct_bytes PSS_KiB")
    for row in rows:
        fill = next(f["Size"] for f in row["frames"] if f["Name"] == "Fill")
        total = sum(f["Count"] * f["Size"] for f in row["frames"])
        print(row["batch"], row["arm"], row["width"], fill, total,
              row["buffers"]["wire"]["bytes"], row["pssKiB"])
    print("Idle misses", misses)
    if misses:
        raise SystemExit(1)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "capture", "report"))
    parser.add_argument("root", type=Path, nargs="?")
    args = parser.parse_args()
    root = args.root.resolve() if args.root else None
    if args.mode == "report":
        replay(root)
    elif root is None:
        parser.error("build and capture require a private directory")
    elif args.mode == "build":
        capture.build(root, edit, "common")
    else:
        capture.measure(root, "common")
