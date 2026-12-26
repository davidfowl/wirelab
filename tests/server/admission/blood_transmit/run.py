"""Repeat the eight-slot Blood workload with Linux software TX timestamps."""
import argparse
from functools import partial
from pathlib import Path
import socket
import time
from unittest.mock import patch

from tests.library import idle_slots
from ..blood_busy import run as busy
from ..transmit_time.run import observed


def stamped(port, slots, *, trace, split, before_send):
    # Preserve the #195 before-send hold for the two control launches only.
    workload = partial(idle_slots.busy, before_send=before_send)
    with patch.object(idle_slots, "busy", workload):
        observed(port, slots, trace=trace, split=split)


def controls():
    for split in (False, True):
        yield dict(repeat=0, apart=True, split=split, logged=True, hold_ms=0, send_hold_ms=busy.HOLD_MS)


def held(port, slots, *, trace, split, before_send):
    """Delay the second write after the attempt marker, before entering sendall."""
    send = socket.socket.sendall
    seen, pauses = set(), {}
    trace["pauses"] = pauses

    def delay(peer, data, *args):
        key = peer.getsockname()[1]
        if key in seen and key not in pauses:
            before = time.monotonic_ns()
            time.sleep(trace["send_hold_ms"] / 1000)
            pauses[key] = [before, time.monotonic_ns()]
        seen.add(key)
        return send(peer, data, *args)

    with patch.object(socket.socket, "sendall", delay):
        stamped(port, slots, trace=trace, split=split, before_send=before_send)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--cpus", nargs=2, type=int, required=True)
    cli.add_argument("--revision", required=True)
    cli.add_argument("--controls", action="store_true")
    args = cli.parse_args()
    if not __debug__ or args.output.resolve().is_relative_to(Path(__file__).resolve().parents[4]):
        cli.error("enable assertions and keep raw captures outside the checkout")
    if args.controls:
        busy.capture(args.output, args.cpus, args.revision, cases=controls, driver=held)
    else:
        busy.capture(args.output, args.cpus, args.revision, driver=stamped)
