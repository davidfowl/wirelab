"""Count poll setup over full process lifetimes. Tracing perturbs timing."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
from time import sleep

from ..queue_full import trial, require
from .calls import summary

PINS = {"guard": "8441c0f6749a250b670dde0af957c5645e9aac6c3956f342fa042ba623d38f8c",
        "reuse": "94a7e56e3ebc8ce730002c987b1d9bd75a3f8d9dc21698b54b4c4a44c484ffd3"}
PLAN = [(count, arm) for count in (1, 2, 4) for arm in PINS]


def traced(binary, count):
    with TemporaryDirectory() as tmp:
        wrapper, output = Path(tmp) / "store", Path(tmp) / "calls"
        # Preserve hosted()'s process identity and descriptor inheritance.
        command = shlex.join(["strace", "-D", "-f", "-qq", "-c", "-U", "calls,errors,name",
                              "-e", "trace=epoll_create1,epoll_ctl,epoll_wait,epoll_pwait,epoll_pwait2",
                              "-o", str(output), str(binary)])
        wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
        wrapper.chmod(0o700)
        data = trial(wrapper, count, 1)
        for _ in range(200):
            if output.exists() and "total" in output.read_text():
                break
            sleep(.01)
        return dict(closed=data["closed"], reused=data["reused"], calls=summary(output.read_text().splitlines()))


def capture(path, binaries):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    with path.open("x") as stream:
        for count, arm in PLAN:
            binary = binaries[arm].resolve()
            require(sha256(binary.read_bytes()).hexdigest() == PINS[arm], "changed build")
            data = traced(binary, count)
            require(sha256(binary.read_bytes()).hexdigest() == PINS[arm], "changed build")
            print(json.dumps(dict(count=count, arm=arm, sha256=PINS[arm], **data)), file=stream, flush=True)


def replay(lines):
    require(len(lines) == len(PLAN), "incomplete syscall capture")
    for line, (count, arm) in zip(lines, PLAN, strict=True):
        row = json.loads(line)
        require((row["arm"], row["count"], row["sha256"]) == (arm, count, PINS[arm]), "identity")
        require(row["closed"] == [0] and row["reused"] == 512, "wrong retirement")
        calls = row["calls"]
        waits = sum(pair[0] for name, pair in calls.items() if "wait" in name)
        require(waits > 0 and calls["epoll_create1"][0] > 0 and calls["epoll_ctl"][0] > 0, "missing calls")
        print(count, arm, calls["epoll_create1"][0], calls["epoll_ctl"][0], waits)


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", nargs=2, type=Path, metavar=("GUARD", "REUSE"))
    args = p.parse_args()
    if args.capture:
        capture(args.file, dict(zip(PINS, args.capture, strict=True)))
    replay(args.file.read_text().splitlines())
