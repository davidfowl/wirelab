"""Replay the model's handovers against two processes running today's public library."""
import signal

from .build import HERE
from .replay import validate
from .run import CONTROLS, WAIT, swap, timeout


def main():
    host = HERE / "bin/Release/net11.0/Host.dll"
    apps = dict(o=host, n=host)
    signal.signal(signal.SIGALRM, timeout)
    for mode in CONTROLS:
        signal.alarm(3 * WAIT)
        try:
            row = swap(apps, ("on", mode, 1, 0), False)
            validate(row, False)
            print(mode, "held POST", "aborted at expiry as expected" if mode == "expire" else "completed",
                  "queued GET served by", row["requests"][-1][-1])
        finally:
            signal.alarm(0)


if __name__ == "__main__":
    main()
