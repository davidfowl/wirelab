"""Compare fixed-length reads before and after the pre-wait check changed."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pulls"))
from report import intervals, summarize
from measure import TRIALS, build, counts, prepare, read_counts, samples, save
from run import REVISIONS

# Use the same application sources as #26. Positive = parent minus candidate.
VERSIONS = {
    "base": REVISIONS["base"],
    "candidate": "9426e139bf272a767189a815407d3717553ac328",
    "parent": "777702dfa61f4d77df6a23348608071fd8934ed9",
}
BUILDS = ("candidate", "parent", "candidate2", "parent2")


def expected_clock(name, data):
    if not data:
        return 1, 1  # Buffered application
    # The first transport read contains the head and a body prefix. The
    # remaining eight waits each need a clock observation before the refill.
    before = 8 if name == "candidate" else data
    return 1, 2 + before + data


def compare(directory, measure):
    if measure:
        directory.mkdir()
        build(directory, prepare, VERSIONS)
        save(directory / "counts.csv", counts(directory, BUILDS))
    pulls = read_counts(directory / "counts.csv", BUILDS, expected_clock)
    if measure:
        save(directory / "samples.csv", samples(directory, BUILDS))
    rows = list(intervals(directory / "samples.csv", BUILDS))
    print(f"{len(rows)} intervals. Positive change means CPU saved by the candidate.")
    for tier, total in TRIALS.items():
        summarize(rows, pulls, tier, 12, BUILDS)
        summarize(rows, pulls, tier, total, BUILDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path, help="run the full comparison in a new directory")
    args = parser.parse_args()
    compare(args.measure.resolve() if args.measure else HERE, args.measure is not None)
