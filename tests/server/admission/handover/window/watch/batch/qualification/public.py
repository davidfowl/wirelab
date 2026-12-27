"""Exercise Blood through the public adapters, keeping default and forced limits separate."""
import argparse
from pathlib import Path

from comparison.boundary.run import PORTS
from tests.interop import server
from tests.library import admission, idle_slots, isolation
from tests.library.consumers import EXAMPLES
from tests.library.handlers import APPS

DEFAULT = 512


def defaults():
    """Use the unmodified application arguments, including no connection override."""
    command, port = EXAMPLES["blood"]
    for trial in range(3):
        with server([*command, str(port)], port):
            isolation.probe(("127.0.0.1", port), DEFAULT - 1)
        print(f"Default {trial + 1}: 511 peers reused after an independent reply", flush=True)
    for silent in (False, True):
        with server([*command, str(port)], port):
            timing = {}
            took = idle_slots.idle(port, DEFAULT, silent, trace=timing)
        print(f"Default silent={silent}: {took * 1000:.2f} ms, client ns {timing}", flush=True)
    with server([*command, str(port)], port):
        took, elapsed = idle_slots.started(port, DEFAULT, 0)
    print(f"Default 511 partial heads preserved, EOF at {elapsed:.2f} ms, waiter {took * 1000:.2f} ms")


def extra():
    """One extra place passes the free-place test but leaves no reason to retire."""
    command, port = EXAMPLES["blood"]
    args = [*command, str(port), "0", str(DEFAULT + 1)]
    with server(args, port):
        isolation.probe(("127.0.0.1", port), DEFAULT - 1)
    with server(args, port):
        try:
            idle_slots.idle(port, DEFAULT, False)
        except AssertionError as error:
            if str(error) != "closed 0 connections for one client":
                raise
            print("Extra place passed free-place reuse, then caught", error)
        else:
            raise AssertionError("expected to detect an extra connection slot")


def isolated():
    """The Blood rows of tests.library.isolation, including the shared store."""
    command, port = EXAMPLES["blood"]
    limit = idle_slots.SLOTS["blood"]
    args = [*command, str(port), *idle_slots.FULL["blood"]]
    address = ("127.0.0.1", port)
    for held in (1, 4, limit - 1):
        for _ in range(3):
            with server(args, port):
                isolation.probe(address, held)
        print(f"{held} idle, 3 independent replies and reuse", flush=True)
    with server(args, port):
        isolation.capacity(address, limit)
    print(f"Waited for release of one of {limit} uploads", flush=True)
    with server(args, port):
        isolation.idle(port, limit, False)
    print(f"Replaced idle peer at {limit}", flush=True)
    port = PORTS["Blood"]
    with server(["comparison/boundary/blood/store", str(port)], port):
        isolation.shared(("127.0.0.1", port))
    print("Shared store updates during idle keep-alive and paused PUT")


def overlapping():
    """The Blood row of tests.library.admission, including a paused response."""
    command, port = APPS["blood"]
    with server([*command, str(port)], port):
        for _ in range(32):
            admission.compete(("127.0.0.1", port))
        admission.paused_writer(("127.0.0.1", port))
    print("32 overlapping pairs, exactly one admitted, charge held during paused response")


if __name__ == "__main__":
    cases = {f.__name__: f for f in (defaults, extra, isolated, overlapping)}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=cases)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run with assertions enabled")
    if (EXAMPLES["blood"][0] != ["examples/blood/hello"] or
            APPS["blood"][0] != ["tests/library/blood/checks"]):
        parser.error("clear BLOOD_EXAMPLE and BLOOD_CHECKS")
    if Path.cwd() != Path(__file__).resolve().parents[8]:
        parser.error("run from the disposable root")
    cases[args.case]()
