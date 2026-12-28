"""Only the process Gen 0 budget changes. Leave the app, library and driver fixed."""
from functools import partial
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ....after_drain.eof.native import capture as native
from .. import run

ARMS = ("stock", "stock3", "repeat")
BUILDS = ("stock",)


def capture(root, mode):
    probe = mode == "probe"
    jobs = partial(native.jobs, arms=ARMS)
    artifacts = partial(native.artifacts, probe=probe, builds=BUILDS)
    with (patch.object(run, "jobs", jobs), patch.object(run, "artifacts", artifacts),
          patch.object(run.retained, "cycle", native.cycle)):
        run.capture(root, mode, output=root / f"three-{mode}.jsonl")


if __name__ == "__main__":
    os.umask(0o077)
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
