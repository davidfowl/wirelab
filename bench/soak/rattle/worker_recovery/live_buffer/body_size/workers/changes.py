"""Compare memory changes with two worker counts without adjusting the verdict."""
import argparse
from pathlib import Path

from .replay import HERE, replay


def changes(periods):
    for before, after in zip(periods, periods[1:]):
        growth = after["quiet"] - before["quiet"]
        yield (growth, after["new"], after["first_upload"],
               growth - 52 * after["new"], growth - 52 * after["first_upload"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    results = replay(args.folder, (HERE / "sha256").read_text().strip())
    print("size start release | change KiB, first head, first upload, remainder by head, by upload | twice")
    for (label, start), row in results.items():
        print(label, start, row["build"], *changes(row["periods"]))
