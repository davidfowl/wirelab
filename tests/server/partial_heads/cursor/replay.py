"""Check worker observations against independent full-prefix positions."""
import argparse
from pathlib import Path
import re

from ...slow_replies.dispatch.report import read, require
from .observe import CASES, VARIANTS
from .timing import PINS, SHORT, parse

MAX_LINE = 8192


def archive(root=None):
    path = (root or Path(__file__).parent) / "events.jsonl"
    return read(path if root and path.is_file() else path.with_suffix(".jsonl.gz"))


def position(prefix):
    return prefix.rfind(b"\n") + 1


def backward(prefix):
    return len(prefix) - position(prefix) + int(b"\n" in prefix)


def check_head(row, original=False):
    short = row["pin"] == SHORT["cursor"]
    old = row["variant"] == "copy" or short
    forget = row["variant"] == "forget" and not original
    heads = CASES[row["case"]]
    require(row["replies"] == len(heads) + 1, "pipeline replies")
    require(len(row["events"]) == sum(map(len, heads)), "cut count")
    events = iter(row["events"])
    for parts in heads:
        prefix = b""
        for part in parts:
            event = next(events)
            require(len(event) == 9 and all(type(i) is int and i >= 0 for i in event), "event")
            prior, start, length, saved, count, changes, skip, guest, seat = event
            require((prior, length, changes) == (len(prefix), len(prefix)+len(part), 1), "receive split")
            no_scan = short and length <= MAX_LINE
            require(start == (0 if forget or no_scan else position(prefix)), "restored cursor")
            # These valid schedules have only printable bytes and CRLF.
            # A final CR alone can extend a line within the bound.
            extends = length - start <= MAX_LINE and b"\n" not in part
            require(skip == int(extends), "extension decision")
            if old:
                comparisons = 0 if no_scan else backward(prefix)
                require(saved == 0, "unexpected cursor")
            else:
                comparisons = 0 if extends else backward(part)
            require(count == comparisons, "scanned bytes")
            if not old:
                expected = position(prefix+part) if b"\n" in part else start
                require(saved == expected, "parked cursor")
            require(0 < guest <= seat, "layout")
            prefix += part


def check(rows, pins=PINS):
    variants = VARIANTS[:2] if pins == SHORT else VARIANTS
    require([(r["variant"], r["case"]) for r in rows] ==
            [(v, name) for v in variants for name in CASES], "schedule")
    builds, layouts = {}, {}
    for r in rows:
        variant, binary = r["variant"], r["binary"]
        require(r["pin"] == pins["copy" if variant == "copy" else "cursor"], "revision")
        require(re.fullmatch("[0-9a-f]{64}", binary) and builds.setdefault(variant, binary) == binary,
                "trace build")
        check_head(r)
        for e in r["events"]:
            require(layouts.setdefault(variant, e[-2:]) == e[-2:], "layout changed")
    require(len(set(builds.values())) == len(variants), "controlled builds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    args = parse(parser)
    rows = archive(args.root or args.bundled)
    check(rows, args.pins)
    for row in rows:
        events = row["events"]
        print(row["variant"], row["case"], "cuts", len(events), "comparisons", sum(e[4] for e in events),
              "guest and slot bytes", *events[0][-2:])
