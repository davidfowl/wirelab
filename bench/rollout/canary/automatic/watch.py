"""Arm one fresh loopback canary and remove its flag on the first bad observation."""
import argparse
import math
import os
from pathlib import Path
import re
import signal
import time

from ..trial import BODY
from .lease import lease

# Seven unbuffered fields from nginx.conf.in. This endpoint always returns
# the same small body. Neither log timing field is an end-to-end deadline.
SECONDS = re.compile(rb"[0-9]+\.[0-9]{3}")
MAX_LINE = 256
# nginx writes a record at once, but Linux makes a write visible page by page.
# A reader can see the first part of a record that crosses a page boundary.
# The rest follows within microseconds. Give up if it does not come.
REST_SECONDS = .25


def reason(line):
    fields = line.split()
    if len(fields) != 7 or not line.endswith(b"\n"):
        return "invalid"
    route, sample, upstream, status, size, elapsed, origin = fields
    if status != b"200" or size != str(len(BODY)).encode() or not SECONDS.fullmatch(elapsed):
        return "invalid"
    if route == b"fallback":
        return "fallback"
    if (route, sample, upstream, origin) == (b"local", b"0", b"-", b"-"):
        return None
    if (route, sample, upstream) == (b"candidate", b"1", b"200") and SECONDS.fullmatch(origin):
        return None
    return "invalid"


def watch(directory: Path, *, window: float, poll: float = .005, cancelled=None) -> str:
    """Own the switch for one run. A manual stop never triggers a rearm."""
    if not all(math.isfinite(t) and t > 0 for t in (window, poll)):
        raise ValueError("window and poll must be positive and finite")
    flag = directory / "enabled"
    log = directory / "attempts.log"
    with log.open("rb") as stream:
        start = os.fstat(stream.fileno())
        if start.st_size or flag.exists():
            raise ValueError("start with a fresh empty log and sampling off")
        until = time.monotonic() + window
        part, since = b"", 0
        with lease(flag, until) as active:
            while active():
                if cancelled is not None and cancelled():
                    return "manual"
                remaining = until - time.monotonic()
                if remaining <= 0:
                    return "deadline"
                try:
                    current = log.stat()
                    if not os.path.samestat(start, current) or current.st_size < stream.tell():
                        return "log-lost"
                    more = stream.readline(MAX_LINE + 1 - len(part))
                except OSError:
                    return "log-lost"
                line = part + more
                if not line:
                    time.sleep(min(poll, remaining))
                    continue
                if not line.endswith(b"\n") and len(line) <= MAX_LINE:
                    now = time.monotonic()
                    if not part:
                        since = now
                    if now - since < REST_SECONDS:
                        part = line
                        if not more:
                            time.sleep(min(poll, remaining))
                        continue
                part = b""
                stop = reason(line) if len(line) <= MAX_LINE else "invalid"
                if stop:
                    return stop
            if time.monotonic() >= until:
                return "deadline"
            return "manual"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="fresh private nginx rehearsal prefix")
    parser.add_argument("--window", type=float, required=True, help="maximum sampling window in seconds")
    args = parser.parse_args()
    # Let the owner leave through finally even if signalled during arming.
    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    stopped = watch(args.directory, window=args.window, cancelled=lambda: stopping)
    print(f"Sampling off ({stopped})")
    if stopped not in ("manual", "deadline"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
