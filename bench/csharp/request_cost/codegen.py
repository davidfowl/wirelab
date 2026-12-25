"""Collect separate untimed FullOpts listings of the HTTP/1.1 reader paths."""
import argparse
import csv
from pathlib import Path
import re
import sys

from run import REVISIONS, digest, execute


def methods(text):
    for block in text.split("; Assembly listing for method ")[1:]:
        match = re.match(r"Wire\+<(Session|ReadRequestAsync|Pump|PayloadAvailable)>d__\d+:MoveNext\(\):this \(FullOpts\)", block)
        if not match:
            continue
        size = re.search(r"; Total bytes of code (\d+)", block)
        if not size:
            raise ValueError("Missing code size")
        yield dict(method=match[1], code_bytes=int(size[1]),
                   cancellation_throws=block.count("CancellationToken:ThrowOperationCanceledException("),
                   clock_calls=block.count("Wire:CheckBodyClock("))


def report(work):
    for name in REVISIONS:
        listing = work / (name + ".asm")
        if listing.exists():
            raise FileExistsError(listing)
        execute(work, name, "off", 1, listing)
        rows = list(methods(listing.read_text()))
        if len(rows) != 4 or len({r["method"] for r in rows}) != 4:
            raise ValueError("Expected four distinct FullOpts state machines")
        library = digest(work / name / "out/Http11.dll")
        for row in rows:
            yield dict(build=name, library_sha256=library, **row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    writer = None
    for result in report(args.work.resolve()):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(result), lineterminator="\n")
            writer.writeheader()
        writer.writerow(result)
