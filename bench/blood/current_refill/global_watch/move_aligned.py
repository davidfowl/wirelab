"""Compare handover protection under different pressure schedules."""
from argparse import ArgumentParser
from pathlib import Path

from . import held_prefix, move_capture as capture, move_replay as check, vacancy_gate as gate

PINS = dict(release=gate.RELEASE_MOVE, aligned=gate.MOVE_ALIGNED)
BUFFERS = dict(armed=gate.ARMED_MOVE, buffers=gate.WORKER_BUFFERS)
LONE = dict(armed=gate.ARMED_MOVE, lone=gate.LONE_HEAD)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("RELEASE", "VARIANT"))
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--pause", action="store_true")
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--armed-move", dest="pins", action="store_const", const=held_prefix.MOVE)
    variant.add_argument("--worker-buffers", dest="pins", action="store_const", const=BUFFERS)
    variant.add_argument("--lone-head", dest="pins", action="store_const", const=LONE)
    args = parser.parse_args()
    pins = args.pins or PINS
    if args.capture:
        capture.capture(args.path, args.capture, args.reverse, pins, args.pause)
    raise SystemExit(check.replay(args.path, args.reverse, args.trace, pins, args.pause))
