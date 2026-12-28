"""Keep the two original guarded admission orders with a separate worker probe."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import public, service

MARKED = "f6189661a6ae0ced366148ce9f34ddd1e9299b0b26b32ac524bc84e22e9cdea4"
PINS = dict(service.PINS, marked=MARKED)
PENDING = dict(plain="eae4feecbadefcd50a99ea7eb1698d81931b06b74977128a5e6706f55367b65f",
               marked="d60195dcbd18f720d63f5dde569c6f9b33e7a47b3bd286d1c04d184fb11c5550")


def capture(file, plain, marked, reverse, pending):
    pins = PENDING if pending else PINS
    original = public.hosts

    def hosts(binary, digest=pins["plain"]):
        return original(binary, digest)

    with patch.multiple(service, MARKED=pins["marked"], PINS=pins), patch.object(public, "hosts", hosts):
        service.capture(file, (plain, marked), reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("plain", type=Path)
    parser.add_argument("marked", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--pending", action="store_true")
    capture(**vars(parser.parse_args()))
