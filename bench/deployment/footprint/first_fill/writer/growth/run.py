"""Repeat the paced trial with an exact 1 KiB value and the original servers."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ... import run
from ...paced import run as paced

PAYLOAD = bytes(range(256)) * 4
store = run.baseline.store


def seed(port, original):
    if original != bytes(range(3)):
        raise ValueError("review the small workload")
    store(port, PAYLOAD)


class Growth:
    command = staticmethod(paced.command)
    check_affinity = staticmethod(paced.check_affinity)
    throttling = staticmethod(paced.throttling)

    @staticmethod
    def summarize(trace, size, waves, delta):
        return dict(body_bytes=len(PAYLOAD), body_sha256=sha256(PAYLOAD).hexdigest(),
                    **paced.summarize(trace, size, waves, delta))


if __name__ == "__main__":
    if os.sched_getaffinity(0) != paced.SERVER:
        raise SystemExit("reserve CPUs 0-3 for servers and CPU 4 for the client")
    with patch.object(run.baseline, "store", seed):
        run.capture(Path(sys.argv[1]).resolve(), sys.argv[2], pacing=Growth)
