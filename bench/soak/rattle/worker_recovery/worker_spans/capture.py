"""Extend the single quiet smaps pass with frame membership and region page counts."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
from time import monotonic_ns
from unittest.mock import patch

from ..fixed_phases import capture as prior
from ..guarded_residency import bands
from ..live_buffer.body_size.workers.maps import observe as maps
from ..report import require

HERE = Path(__file__).parent
PAGES = 2051
BELOW = PAGES - 2
PRESENT = bytes(i >> 7 for i in range(256))
original = bands.observe


def regions(lines):
    # Keep location only until matching the live child's poll frames.
    headers = []
    for line in lines:
        field = line.split()[0]
        if re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", field):
            headers.append(tuple(int(x, 16) // bands.PAGE for x in field.split("-")))
    totals, areas = {}, []
    for (low, high), (kind, values) in zip(headers, maps.groups(lines), strict=True):
        require((high - low) * 4 == values["Size"], "mapping size")
        counter = totals.setdefault(kind, Counter())
        counter.update(values)
        counter["regions"] += 1
        if kind == "nh":
            areas.append((low, high, values["Rss"]))
    return totals, areas


def classify(areas, frames):
    pages = sorted(frames.values())
    require(len(pages) == 64 and all(b - a >= PAGES for a, b in zip(pages, pages[1:])),
            "overlapping regions")
    rows = []
    for low, high, rss in areas:
        count = sum(low <= p - BELOW and p + 2 <= high for p in pages)
        rows.append([count, (high - low) * 4, rss])
    require(sum(r[0] for r in rows) == 64, "region crosses nh boundary")
    return sorted(rows)


def outside(raw, mask):
    require(len(raw) == 8 * PAGES, "short region read")
    require(bands.mask(raw[-8 * (bands.BELOW + 2):-8]) == mask, "band changed")
    present = raw[7::8].translate(PRESENT)
    return [sum(present[:BELOW - bands.BELOW]), present[-1]]


class Scan:
    def __init__(self, stream):
        self.stream = stream
        self.pending = None
        self.count = 0

    def measure(self, pid):
        require(self.pending is None, "unmatched map")
        start = monotonic_ns()
        with Path(f"/proc/{pid}/smaps").open() as source:
            totals, areas = regions(source.readlines())
        self.pending = pid, areas
        return start, monotonic_ns(), totals

    def observe(self, pid, tasks):
        frames, bits, elapsed, attempts = original(pid, tasks)
        start = monotonic_ns()
        require(self.pending and self.pending[0] == pid, "missing map")
        areas = classify(self.pending[1], frames)
        self.pending = None
        root = Path(f"/proc/{pid}")
        edges = [None] * len(tasks)
        with (root / "pagemap").open("rb", buffering=0) as table:
            for index, page in frames.items():
                raw = os.pread(table.fileno(), 8 * PAGES, 8 * (page - BELOW))
                edges[index] = outside(raw, bits[index])
        require(bands.windows(root, tasks) == frames, "poll frames changed during scan")
        row = dict(areas=areas, edges=edges, bands=bits, index=self.count, ns=monotonic_ns() - start)
        print(json.dumps(row, separators=(",", ":")), file=self.stream, flush=True)
        self.count += 1
        return frames, bits, elapsed, attempts


def capture(root, dest, reverse):
    name = "review" if reverse else "first"
    cold = prior.previous.paired.pages.cold
    with (dest / f"{name}-regions.jsonl").open("x") as stream:
        scan = Scan(stream)
        with patch.object(cold, "measure", scan.measure), patch.object(bands, "observe", scan.observe):
            status = prior.capture(root, dest, reverse)
        require(scan.pending is None and scan.count == 24, "region coverage")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
