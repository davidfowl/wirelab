"""Start each room's watch on the recursive caller path."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, reply_spare
from ..switch_build import change


def caller(src):
    return change(src, "if index == 0 { start_watch(listener, options) }",
                  "if index + 1 == options.workers.to_u64() { start_watch(listener, options) }")


def compile_host(binary, example):
    original = reply_spare.workers
    with patch.object(reply_spare, "workers", lambda src: caller(original(src))):
        armed_idle.compile_host(binary, example)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
