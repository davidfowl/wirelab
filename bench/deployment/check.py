"""Exercise each recorded build in a fresh process outside the timed rounds."""
import argparse
from pathlib import Path

from comparison.boundary import run as boundary
from .report import read, report
from .run import BUILDS, fingerprints, launch


def verify(folder, record):
    with record.open() as stream:
        builds, trials = read(stream)
    if report(trials) or fingerprints(folder, trials) != builds:
        raise ValueError("expected completed trials and the same builds")
    sequences = boundary.histories()
    for name in trials:
        engine, _ = BUILDS[name]
        if name == "repeat":
            continue  # Same executable, runtime and arguments as shared.
        if name == "nginx":
            engine = "nginx"  # The upstream behavior profile, independent of worker count.
        with launch(folder, name) as (proc, port, _):
            boundary.check_pipeline(engine, port)
            boundary.check_replacement(engine, port)
            boundary.check_bodyless(engine, port)
            boundary.check_lengths(engine, port)
            boundary.check_empty_trailers(engine, port)
            boundary.check_links(engine, port)
            for rows in sequences:
                boundary.check_history(port, rows)
            if proc.poll() is not None:
                raise RuntimeError("server exited")
        print(name, "passed including", len(sequences), "Lean histories", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("the store checks require assertions")
    verify(args.builds, args.record)
