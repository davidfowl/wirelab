"""Keep both marked and plain single-report admission checks."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import service, vacancy_gate

PINS = dict(plain=vacancy_gate.LONE_HEAD, marked="42a28f392b7b4dcf95859d371c4063e81610968dffa02aa775022a1583e0cb89")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("binary", type=Path, nargs=2, metavar="BINARY")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    with patch.multiple(service, MARKED=PINS["marked"], PINS=PINS):
        service.capture(args.file, args.binary, args.reverse)
