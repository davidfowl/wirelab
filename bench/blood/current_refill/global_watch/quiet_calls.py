"""Count poll setup during split waves, including startup and teardown."""
from argparse import ArgumentParser
import gzip
import json
from pathlib import Path
import shlex
from time import sleep

from . import calls, public
from .. import dispatch, split
from ..gates import require

PINS = dict(guard=public.PIN, quiet=public.QUIET)
PLAN = [("1", "guard"), ("1", "quiet"), ("2", "quiet"),
        ("2", "guard"), ("4", "guard"), ("4", "quiet")]


def trace(host):
    log = host.with_suffix(".summary")
    command = shlex.join(["strace", "-D", "-f", "-qq", "-c", "-U", "calls,errors,name",
                          "-e", "trace=epoll_create1,epoll_ctl,epoll_wait,epoll_pwait,epoll_pwait2",
                          "-o", str(log)])
    host.write_text(host.read_text().replace("exec ", f"exec {command} "))
    row = split.trial(host, True, analyze=lambda t: dict(trace=t))
    for _ in range(200):
        if log.exists() and "total" in log.read_text():
            break
        sleep(.01)
    return dict(row, summary=log.read_text().splitlines())


def capture(path, binaries):
    with public.hosts(binaries[0].resolve()) as guard, public.hosts(binaries[1].resolve(), public.QUIET) as quiet, \
            gzip.open(path, "xt") as out:
        for name, arm in PLAN:
            row = dict(name=name, arm=arm, sha256=PINS[arm])
            try:
                row.update(trace(dict(guard=guard, quiet=quiet)[arm][name]))
            except (OSError, AssertionError, RuntimeError, ValueError) as exc:
                row.update(failure=repr(exc))
            print(json.dumps(row), file=out, flush=True)
            print(name, arm, row.get("failure", row.get("waiter_ms")), flush=True)


def replay(path):
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, (name, arm) in zip(stream, PLAN, strict=True):
            data = json.loads(line)
            require("failure" not in data and (data["name"], data["arm"], data["sha256"])
                    == (name, arm, PINS[arm]), "trace identity")
            elapsed = dispatch.path(data["trace"])["elapsed"]
            require(round(data["waiter_ms"] * split.MS) == elapsed and
                    data["passed"] is (elapsed < dispatch.LIMIT), "deadline")
            failed |= not data["passed"]
            counts = calls.summary(data["summary"])
            waits = sum(c[0] for key, c in counts.items() if "wait" in key)
            opens, controls = counts["epoll_create1"][0], counts["epoll_ctl"][0]
            require(min(waits, opens, controls) > 0, "empty trace")
            print(name, arm, opens, controls, waits, elapsed / split.MS)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("GUARD", "QUIET"))
    args = parser.parse_args()
    if args.capture:
        capture(args.file, args.capture)
    raise SystemExit(replay(args.file))
