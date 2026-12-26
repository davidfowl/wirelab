"""Check both directions of a duplex exchange on a loopback progress adapter."""
import argparse
from pathlib import Path

from .wire import Stalled, drive, overlap, serving, trial


def serial_control(server, mode, stage):
    with serving([server, mode]) as (proc, address):
        try:
            overlap(address, "overlap")
        except Stalled as error:
            if str(error) != stage:
                raise
            # A dead process or an unresponsive listener is not a witness.
            drive(address, 1)
            assert proc.poll() is None
            print(f"{mode} stalled at {stage}, second connection passed", flush=True)
        else:
            raise AssertionError(f"{mode} escaped. Check effective socket buffers.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=Path)
    parser.add_argument("--controls", action="store_true", help="require the serialized and uncancelled producers")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.controls:
        serial_control(args.server, "read-first", "first response chunk")
        serial_control(args.server, "write-first", "upload")
        with serving([args.server, "uncancelled"]) as (_, address):
            overlap(address, "uncancelled")
            print("Original write still pending at the three-second observer check", flush=True)
    for mode in ("overlap", "blocked", "shutdown", "incomplete"):
        if mode == "shutdown":
            trial(args.server, held=1)
        else:
            trial(args.server, mode=mode)
        print(f"{mode} passed", flush=True)


if __name__ == "__main__":
    main()
