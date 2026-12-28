"""Count Linux send operations on complete responses, separate from timing."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
from time import sleep

from tests.library.idle_slots import Client, GET, request
from . import calls, vacancy_gate
from ..queue_full import batch, hosted, require

PINS = {"registered": vacancy_gate.ARMED_PRESSURE, "single": vacancy_gate.ONE_BUFFER}
CONTROL = {"split": "5cf9caa7b4db2463db2084bb07c53fb9fe2390273388cf441c0d2b7e355a4a68"}
STORE = "37b9ed648606a8aa55e464da327de54b6d1b07cf80d772f0f52fcbfc49110fcd"


def observe(binary):
    with TemporaryDirectory() as tmp:
        wrapper, output = Path(tmp) / "example", Path(tmp) / "calls"
        command = shlex.join(["strace", "-D", "-f", "-qq", "-c", "-U", "calls,errors,name",
                              "-e", "trace=sendmsg,sendto,writev", "-o", str(output), str(binary)])
        wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
        wrapper.chmod(0o700)
        with hosted(wrapper, 1, 8) as (proc, port), Client(port) as client:
            batch.keep(client.get(GET + GET[:1]))
            for _ in range(39):
                batch.keep(client.get(GET[1:] + GET[:1]))
            close = request(b"GET", b"/", b"Connection: close\r\n")
            require(client.get(close[1:]).get("Connection", "").lower() == "close", "close")
            require(client.reader.read(1) == b"" and proc.poll() is None, "EOF or server")
        for _ in range(200):
            if output.exists() and "total" in output.read_text():
                break
            sleep(.01)
        return calls.summary(output.read_text().splitlines())


def capture(path, binaries, pins=PINS):
    require(__debug__, "enable assertions")
    with path.open("x") as stream:
        for (arm, digest), binary in zip(pins.items(), binaries, strict=True):
            require(sha256(binary.read_bytes()).hexdigest() == digest, "identity")
            row = dict(arm=arm, sha256=digest)
            try:
                row.update(calls=observe(binary.resolve()), checked=41)
            except (OSError, AssertionError, ValueError) as error:
                row.update(failure=repr(error))
            print(json.dumps(row), file=stream, flush=True)
            require(sha256(binary.read_bytes()).hexdigest() == digest, "changed binary")


def replay(path, pins=PINS):
    with path.open() as stream:
        for line, (arm, digest) in zip(stream, pins.items(), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["arm"], row["sha256"], row["checked"]) ==
                    (arm, digest, 41), "identity or incomplete")
            # These snapshots observed complete sends. A short write could
            # legitimately change the count. Keep that run for review.
            operation = "sendmsg" if arm == "split" else "sendto"
            require(row["calls"] == {operation: [41, 0]}, "unexpected send trace")
            print(arm, row["calls"])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--control", action="store_true")
    parser.add_argument("--capture", nargs="+", type=Path)
    args = parser.parse_args()
    pins = CONTROL if args.control else PINS
    if args.capture:
        if len(args.capture) != len(pins):
            parser.error("expected " + ", ".join(pins))
        capture(args.path, args.capture, pins)
    replay(args.path, pins)
