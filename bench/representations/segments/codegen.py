"""Summarize complete Wire JIT bodies without publishing machine-specific addresses."""
import argparse
import csv
from pathlib import Path
import re
import sys

NAMES = {"LineBytes", "ReadLineBytes", "TryBufferedLine", "ReadMore", "BufferedLength",
         "RequestLine", "ParseRequestLine", "Field", "Session", "Pump", "Fill"}


def bodies(path):
    text = path.read_text()
    for block in text.split("; Assembly listing for method ")[1:]:
        header = block.splitlines()[0]
        match = re.match(r"Wire(?:\+<(\w+)>d__\d+:MoveNext|:(\w+))\(", header)
        if not match:
            continue
        move, method = match.groups()
        if (move or method) not in NAMES:
            continue
        tier = header.rsplit(" (", 1)[-1].rstrip(")")
        if tier not in ("FullOpts", "Tier1", "Tier1-OSR"):
            continue
        size = re.search(r"; Total bytes of code (\d+)", block)
        if not size:
            print("Incomplete body omitted", move or method, tier, file=sys.stderr)
            continue
        body = block[:size.start()]
        name = move + ".MoveNext" if move else method
        calls = [s for s in body.splitlines() if s.strip().startswith(("call ", "jmp "))]
        def sites(target):
            return sum(target in s for s in calls)
        yield [name, tier, int(size[1]), sites("AsyncMethodBuilderCore:Start"),
               sites("Wire:BufferedLength("), sites("Wire:ReadMore("), sites("SpanHelpers:Memmove("),
               sites("CORINFO_HELP_RNGCHKFAIL"), sites("CORINFO_HELP_NEWSFAST"), body.count("vpshufb")]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("listings", type=Path)
    root = parser.parse_args().listings
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("build,method,tier,bytes,builder_start,probe,read_more,memmove,range_fail,new_fast,vpshufb".split(","))
    for version in ("before", "after"):
        for setting in ("0", "1"):
            for row in bodies(root / version / (setting + ".asm")):
                writer.writerow([version, *row])
