"""Bracket the client's EOF read without changing any reply verification."""
from argparse import ArgumentParser
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from . import turnover, vacancy_gate

PINS = dict(plain=vacancy_gate.ARMED_MOVE,
            marked="dafcb322b882cf519c81e6ba962cd30493cdf1f44d4b699f15844974ba837aec")


class Reader:
    def __init__(self, reader, peer, observations):
        self.readline = reader.readline
        self.close = reader.close
        self.direct = reader.read
        self.peer = peer
        self.observations = observations

    def read(self, size=-1):
        # response() reads the exact body. announced() alone reads to EOF.
        if size != -1:
            return self.direct(size)
        begin = monotonic_ns()
        result = self.direct()
        end = monotonic_ns()
        self.observations.append([self.peer.getsockname()[1], begin, end, len(result)])
        return result


def capture(path, plain, marked, reverse):
    split = turnover.split
    run = split.trial
    client = split.idle_slots.Client
    connect = client.__init__

    def observed(*args, **kwargs):
        observations = []

        def opened(self, port):
            connect(self, port)
            self.reader = Reader(self.reader, self.peer, observations)

        with patch.object(client, "__init__", opened):
            return dict(run(*args, **kwargs), reads=observations)

    with patch.multiple(turnover, MARKED=PINS["marked"], PINS=PINS), \
            patch.object(split, "trial", observed):
        turnover.capture(path, (plain, marked), reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("plain", type=Path)
    parser.add_argument("marked", type=Path)
    parser.add_argument("--reverse", action="store_true")
    capture(**vars(parser.parse_args()))
