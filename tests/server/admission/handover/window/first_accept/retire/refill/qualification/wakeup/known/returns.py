"""Compare 16 returning clients with eight places, including every attempt."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from tests.server.admission.handover.comparison import nginx, report, run
from .compare import HERE, PINS, require


def schedule():
    for number in (1, 2):
        for name in PINS if number == 1 else reversed(PINS):
            yield number, name


def capture(root, reference):
    for number, name in schedule():
        binary = reference if name == "nginx" else root/name/"examples/blood/probe"
        digest = sha256(binary.read_bytes()).hexdigest()
        require(digest == PINS[name], "different binary")

        def command(folder, policy, port, limit, work):
            if policy == "nginx":
                return nginx.command(binary, work, port, limit)
            return [str(binary), str(port), "0", str(limit)]

        with patch.object(run, "command", command), run.listener(root, name, 8) as (pid, port):
            result = asyncio.run(run.drive(pid, port, 16, 5, number))
        print(json.dumps(dict(server=name, round=number, limit=8, clients=16,
                              sha256=digest, seconds=5, **result)), flush=True)


def review(path):
    with patch.object(report, "SERVERS", tuple(PINS)), patch.object(report, "CASES", ((8, 16),)):
        with path.open() as stream:
            rows = report.read(stream)
        for key, (number, name) in zip(rows, schedule(), strict=True):
            require(key == (8, 16, name, number) and rows[key]["sha256"] == PINS[name], "wrong run")
        report.report(rows, 2)
        return rows


if __name__ == "__main__":
    if len(sys.argv) == 3:
        require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
        capture(Path(sys.argv[1]), Path(sys.argv[2]))
    else:
        review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE/"returns.jsonl")
