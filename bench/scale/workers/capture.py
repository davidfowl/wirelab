"""Repeat the formerly skipped Blood rows beside Go and two nginx configurations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from bench.scale.active import run as active
from bench.scale.idle import run as idle
from comparison.boundary.run import HERE as BOUNDARY

ENGINES = ("Blood", "nginx", "nginx x4", active.CONTROL, "Go")
ROUNDS = 5
BUSY = (1000,)
QUIET = (1000, 10000)


def fingerprints(args):
    files = {"blood": BOUNDARY / "blood/store", "nginx": args.nginx,
             "go-origin": args.go_origin, "active": args.load}
    return {name: sha256(path.read_bytes()).hexdigest() for name, path in files.items()}


def busy(args):
    for number, size, name in active.plan(ROUNDS, ENGINES, BUSY):
        row = active.trial(name, size, args.load, args.go_origin, args.nginx)
        yield dict(round=number, clients=size, server=name, **row)


def capture(args):
    args.output.mkdir(parents=True)
    ids = fingerprints(args)
    args.server, args.rounds, args.size = ENGINES, ROUNDS, QUIET
    for mode, rows in (("active", busy(args)), ("quiet", idle.matrix(args, args.load))):
        with (args.output / (mode + ".jsonl")).open("x") as stream:
            for row in rows:
                print(mode, row["round"], row["clients"], row["server"], row["status"], flush=True)
                print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
    if ids != fingerprints(args):
        raise RuntimeError("binary changed during capture")
    (args.output / "artifacts.json").write_text(json.dumps(ids, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("load", "go-origin", "nginx"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("output", type=Path)
    if not __debug__:
        parser.error("response checks require assertions")
    capture(parser.parse_args())
