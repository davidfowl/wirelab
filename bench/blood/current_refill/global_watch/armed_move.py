"""Wake on first idle return and remember matching donor release."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, build, release_move


def compile_host(binary, store=False):
    candidate = build.candidate

    def combined(src, first):
        return armed_idle.armed(candidate(src, first))

    with patch.object(build, "candidate", combined):
        release_move.compile_host(binary, marked=False, store=store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--store", action="store_true")
    compile_host(**vars(parser.parse_args()))
