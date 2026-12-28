"""Run the original watch-only duration trial with retry in the measured slot."""
import json
import os
from pathlib import Path
import resource
import sys
from unittest.mock import patch

from ...duration import capture as previous

PORT = 28861


def capture(root):
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("require assertions and four processors")
    if previous.digest(root / "stock/Http11.dll") == previous.digest(root / "retry/Http11.dll"):
        raise ValueError("unchanged library")
    get = previous.GET.replace(str(previous.run.PORT).encode(), str(PORT).encode())
    with (patch.object(previous.run, "PORT", PORT), patch.object(previous, "GET", get),
          (root / "duration.jsonl").open("x") as log):
        for arm, number in previous.schedule():
            name = "retry" if arm == "stock" else arm
            print(name, number, flush=True)
            row = previous.measure(root, name, number)
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    capture(Path(sys.argv[1]).resolve())
