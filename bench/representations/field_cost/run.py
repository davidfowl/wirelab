"""Run all four combinations against the same request bytes and endpoint consumer."""
import argparse
import csv
from functools import partial
from pathlib import Path
import sys

from bench.representations.borrowing import build, checks, codegen, component, run, verify

BUILDS = ("before", "classified", "helper", "both")
ROUNDS = dict(serial=64, pipeline=128, split=64, repeat=192, controls=192)


def sizes(output):
    names = [*codegen.METHODS, "split_field", "parse_parts"]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "text", *names, *("calls_" + m for m in names[1:])])
    for trial in BUILDS:
        writer.writerow([trial, *codegen.measure(output / trial / "blood", names=names)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("mode", choices=["build", "verify", "split-check", "codegen", "heads", *ROUNDS])
    parser.add_argument("--server-cpu", type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    root, output = Path.cwd(), args.output.resolve()
    if args.mode == "build":
        for trial in BUILDS:
            build.build(root, output, trial)
            component.compile_trial(output, trial)
    elif args.mode == "codegen":
        sizes(output)
    elif args.mode == "heads":
        component.measure(output, builds=BUILDS)
    elif args.mode in ("verify", "split-check"):
        action = verify.verify if args.mode == "verify" else checks.check
        for trial in BUILDS:
            action(root, trial)
    else:
        if args.server_cpu is not None:
            run.run.server = partial(run.pinned, run.run.server, args.server_cpu)
        run.compare(output, args.mode, ROUNDS[args.mode], 8, builds=BUILDS)
