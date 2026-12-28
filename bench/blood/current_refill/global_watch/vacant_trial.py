"""Record and check admission on the ordinary and seat-marked vacancy probe."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import public, seat_capture, turnover_seat as seat
from ..gates import require

PINS = dict(plain="a1de3ffb2789ee5bfea7347393bc51bb955c4a95521d6ab3a418f65135e53fe9",
            marked="20e018b0b062912171f86d4d0e69769cc6686db60dc668f95604faadbe345cb8")


def capture(path, binaries, reverse):
    original = public.hosts

    def hosts(binary, digest=PINS["plain"]):
        return original(binary, digest)

    with patch.multiple(seat_capture, MARKED=PINS["marked"], PINS=PINS), patch.object(public, "hosts", hosts):
        seat_capture.capture(path, binaries, reverse)


def unpack(row):
    marks, flags = [], {}
    for line in row["marks"]:
        flag, mark = line.split(" ", 1)
        port = int(mark.split()[0])
        require(flag in ("0", "1") and flags.setdefault(port, flag) == flag, "accept path")
        marks.append(mark)
    view = original_associate(dict(row, marks=marks))
    return view, int(flags[row["trace"]["waiter"]["port"]])


original_associate = seat.associate


def replay(path, reverse, trace):
    def associate(row):
        view, probed = unpack(row)
        print("probe", probed, "first attempt and release ms, release to accept and accept to verified us",
              (view.first - view.start) / 1e6, (view.freed - view.start) / 1e6,
              (view.accepted - view.freed) / 1e3, (view.received - view.accepted) / 1e3)
        return view

    with patch.object(seat_capture, "PINS", PINS), patch.object(seat, "associate", associate):
        return seat.replay(path, reverse, trace)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("PLAIN", "MARKED"))
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.file, args.capture, args.reverse)
    raise SystemExit(replay(args.file, args.reverse, args.trace))
