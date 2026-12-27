"""Delay only the client event loop once. Never score this as an ordinary run."""
from contextlib import contextmanager
import asyncio
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns, sleep
from unittest.mock import patch

from .capture import capture, observed

HOLD = 300
ARMS = ("client", "watch")


@contextmanager
def suspended(at_wake):
    pause = []
    original = asyncio.sleep

    def hold():
        pause.append(monotonic_ns())
        sleep(HOLD/1000)
        pause.append(monotonic_ns())

    async def delayed(seconds, *args, **kwargs):
        result = await original(seconds, *args, **kwargs)
        if not pause and seconds == .03:
            if at_wake:
                hold()
            else:
                # Let this wake complete, then stall the loop between turns.
                pause.append(None)
                def between():
                    pause.clear()
                    hold()
                asyncio.get_running_loop().call_soon(between)
        return result

    with patch.object(asyncio, "sleep", delayed):
        yield pause


def points():
    for at_wake in (True, False):
        for arm in ARMS if at_wake else ARMS[::-1]:
            yield arm, at_wake


if __name__ == "__main__":
    capture.require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
    root = Path(sys.argv[1]).resolve()
    for arm, at_wake in points():
        binary = root/("trace" if arm == "watch" else "ordinary")/"blood"
        with suspended(at_wake) as pause:
            row = observed(binary, "crowded")
        row.update(arm=arm, at_wake=at_wake, pause=pause)
        print(json.dumps(row, separators=(",", ":")), flush=True)
