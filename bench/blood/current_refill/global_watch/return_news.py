"""Keep reports until the existing atomic put_back on the batch store."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import batch, build, news
from ..switch_build import change


def defer(src):
    start, rest = src.split("priv fn await_head(")
    head, tail = rest.split("priv const LARGE_REPLY_BYTES")
    head = change(head, "        forget_news(listener.room, place)\n", "")
    head = change(head, "place: u64,", "_place: u64,")
    return start + "priv fn await_head(" + head + "priv const LARGE_REPLY_BYTES" + tail


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    args = p.parse_args()
    original = build.candidate
    with patch.object(build, "candidate", lambda *a: batch.batch(original(*a))), \
            patch.object(news, "retry", defer):
        build.build(args.binary.resolve(), guarded=True, news=True)
