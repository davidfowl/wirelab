"""Run adjacent .NET shutdown checks with the same observer and CPU affinity."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.server.shutdown.competition import competition
from ..capture import trial
from . import build, detail

ARMS = ("plain", "wrapper", "trace", "dump")


def order():
    # A balanced Latin square. Each arm appears once in each position,
    # and each adjacent ordered pair occurs once per placement.
    for index in range(4):
        for busy in (False, True) if index % 2 == 0 else (True, False):
            for offset in (0, 1, 3, 2):
                yield index, busy, ARMS[(index + offset) % 4]


def diagnostics():
    # No pooling with the comparison. The extra awaiter changes callbacks.
    for index in range(2):
        for busy in (False, True):
            for arm in (("detail", "hold") if index == int(busy) else ("hold", "detail")):
                yield index, busy, arm


def capture(work, apps, diagnostic):
    allowed = sorted(os.sched_getaffinity(0))
    if len(allowed) < 2:
        raise ValueError("need two allowed CPUs")
    cpu, other = allowed[:2]
    fingerprints = {k: [sha256(file.read_bytes()).hexdigest()
                        for file in (dll, dll.with_name("Http11.dll"))]
                    for k, dll in apps.items()}
    os.sched_setaffinity(0, {cpu})
    for index, busy, arm in diagnostics() if diagnostic else order():
        name = dict(hold="detail", dump="trace").get(arm, arm)
        server = cpu if busy else other
        path = work / f"{index}-{busy}-{arm}.json"
        env = dict(WIRELAB_DUMP=str(int(arm == "dump")), WIRELAB_HOLD_THIRD=str(int(arm == "hold")))
        args = () if diagnostic else ("--shutdown",)
        with patch.dict(os.environ, env), competition(busy):
            row = trial(apps[name], path, "none", server, arguments=args)
        print(json.dumps(dict(block=index, busy=busy, cpu=cpu, server=server, arm=arm,
                              binaries=fingerprints[name], **row), separators=(",", ":")), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--detail", action="store_true", help="trace the last cancelled read and run the hold control")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        apps = dict(detail=detail.build(work)) if args.detail else build.adapters(work)
        capture(work, apps, args.detail)


if __name__ == "__main__":
    main()
