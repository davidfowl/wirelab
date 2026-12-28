"""Use the same heap census after reloading the stream field."""
import json
import os
from pathlib import Path
import resource
import sys

from ..heap import capture, report
from .edit import edit

HERE = Path(__file__).parent


if __name__ == '__main__':
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    mode = sys.argv[1]
    root = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
    if mode == "build" and root:
        capture.build(root, edit, "reload")
    elif mode == "capture" and root:
        capture.measure(root, "reload")
    elif mode == "report":
        rows = list(map(json.loads, ((root or HERE) / "frames.jsonl").read_text().splitlines()))
        misses = report.replay(rows, root, "reload", 120)
        print(sum(r["checked"] for r in rows), "GETs")
        for row in rows:
            fill = next(f["Size"] for f in row["frames"] if f["Name"] == "Fill")
            print(row["arm"], row["width"], fill, "bytes per Fill")
        print("idle misses", misses)
        if misses:
            raise SystemExit(1)
    else:
        raise ValueError("need build or capture with a directory, or report")
