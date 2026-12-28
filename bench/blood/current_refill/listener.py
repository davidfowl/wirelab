"""Run #303 directly against a native Blood example, without rebuilding it."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.gap.identity.replay import clients
from ..one_waiter.guard import surplus
from .capture import burst, capture
from .window import observe


def check(binary):
    capture.require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    digest = sha256(binary.read_bytes()).hexdigest()
    failed = False
    with TemporaryDirectory() as directory:
        # handover.run.listener selects its 8-place arguments by name.
        program = Path(directory)/"blood"
        program.symlink_to(binary)
        for case in ("return", "quiet", "single"):
            if case == "single":
                row = dict(slots=24, waiting=1, **burst(program, 24, 1))
                row["passed"] = surplus(row) == 0
            else:
                row = observe(program, case)
                clients(row)
            print(json.dumps(dict(row, case=case, sha256=digest)), flush=True)
            failed |= not row["passed"]
    capture.require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
    return int(failed)


if __name__ == "__main__":
    sys.exit(check(Path(sys.argv[1]).resolve(strict=True)))
