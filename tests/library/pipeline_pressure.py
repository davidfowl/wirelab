"""Repeat the Linux pipeline-pressure observations, including explicit .NET cancellation."""
import argparse
from dataclasses import asdict
import json

from conformance.pipeline_pressure import MODES, exchange
from tests.library.handoff import CLIENTS, RATTLE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    if RATTLE.read_bytes() != RATTLE.with_suffix(".verdict").read_bytes():
        raise ValueError("native Rattle verdict mismatch")
    for trial in range(1, args.repeat + 1):
        for name, client in CLIENTS.items():
            modes = (*MODES, "cancel") if name == ".NET 11" else MODES
            for mode in modes:
                row = exchange([*client, "--pipeline-pressure"], mode)
                print(json.dumps(dict(trial=trial, client=name, **asdict(row))), flush=True)


if __name__ == "__main__":
    main()
