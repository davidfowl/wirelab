"""Exercise the original request shapes and cross the final connection quota."""
from argparse import ArgumentParser
from contextlib import contextmanager
import json
import os
from pathlib import Path
from subprocess import PIPE
import sys
from time import sleep
from unittest.mock import patch

from ..packed import run as baseline
from ..packed.run import CASES, observe, previous, require, timing
from .build import BASE

HERE = Path(__file__).parent
ARMS = ("copy", "lazy")
PINS = dict.fromkeys(ARMS, BASE)


@contextmanager
def pair():
    with patch.dict(timing.BUILD, cursor="lazy", cursorRepeat="lazy"), \
            patch.object(previous, "PINS", PINS), patch.object(previous, "VARIANTS", ARMS):
        yield


def quota(root, arm, traced):
    binary = root / ("checked" if traced else "plain") / arm
    command = [str(binary), str(observe.PORT)]
    paused, closes = [], []
    head = b"POST /echo HTTP/1.1\r\nHost: example.org\r\nContent-Length: 3\r\nX: "
    with observe.server(command, observe.PORT, stderr=PIPE if traced else None) as proc, \
            observe.connect(observe.PORT) as peer, peer.makefile("rb") as reader:
        def verify(i, body):
            fields = observe.response(reader, 200, body)
            if fields.get("Connection", "").lower() == "close":
                closes.append(i)
            require(closes == ([100] if i == 100 else []), "last response")

        def wait(prefix):
            if traced:
                paused.append(observe.receive(proc, prefix))
            else:
                sleep(.02)

        for i in range(1, 99):
            peer.sendall(observe.GET)
            verify(i, observe.HELLO)
        peer.sendall(head)
        wait(head)
        # A new head arrives behind the previous body in the very same write.
        peer.sendall(b"a\r\n\r\n099P")
        verify(99, b"099")
        wait(b"P")
        peer.sendall(head[1:])
        wait(head)
        peer.sendall(b"b\r\n\r\n100")
        verify(100, b"100")
        require(reader.read(1) == b"" and proc.poll() is None, "expected EOF")
    if traced:
        proc.stderr.close()
    print(json.dumps(dict(pin=BASE, binary=timing.digest(binary), arm=arm, trace=traced,
                          paused=paused, closes=closes, replies=100, eof=True)), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["observe", "quota", "guards", "shared", "apart", "report"])
    parser.add_argument("root", type=Path, nargs="?")
    args = parser.parse_args()
    if not __debug__ or (not args.root and args.action != "report"):
        parser.error("capture needs ROOT and all runs require assertions")
    root = (args.root or HERE).resolve()
    action = args.action
    if action == "observe":
        for case, heads in CASES.items():
            observe.trial(root, "lazy", case, heads, baseline.PINS)
    elif action == "quota":
        quota(root, "lazy", True)
        for arm in ARMS:
            quota(root, arm, False)
    else:
        with pair():
            if action == "guards":
                previous.guards(root)
            elif action == "report":
                previous.summarize(baseline.measurements(root))
            else:
                os.sched_setaffinity(0, timing.PLACEMENT[action][0])
                failed = [c for c in timing.cases() if timing.trial(root, action, *c, PINS)]
                if failed:
                    sys.exit(f"missed one-second probe deadline in {failed}")
