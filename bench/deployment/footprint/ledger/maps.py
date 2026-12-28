"""Heuristic PSS within the main heap and glibc-shaped arena mappings."""
from pathlib import Path
import re

from bench.deployment.footprint.memory import mappings


def classify(lines):
    # Get sizes, PSS and ordinary categories from the same smaps snapshot.
    ranges, pages = mappings(lines)
    headers = [line.split(maxsplit=5) for line in lines if re.match("^[a-f0-9]+-", line)]
    size = 64 << 20
    for i, (lo, hi) in enumerate(ranges):
        fields = headers[i]
        if len(fields) == 6 and fields[5].strip() == "[heap]":
            name = "mainHeap"
        elif (i + 1 < len(ranges) and lo % size == 0 and ranges[i + 1] == (hi, lo + size)
              and len(fields) == len(headers[i + 1]) == 5
              and fields[1] == "rw-p" and headers[i + 1][1] == "---p" and pages[i + 1][1] == 0):
            name = "arenaShape"
        else:
            continue
        if pages[i][0] != "other":
            raise ValueError("ambiguous heap mapping")
        pages[i] = name, pages[i][1]
    return ranges, pages


def snapshot(pid):
    ranges, pages = classify(Path(f"/proc/{pid}/smaps").read_text().splitlines())
    sizes = [hi - lo for (lo, hi), (k, _) in zip(ranges, pages, strict=True)
             if k in ("mainHeap", "arenaShape")]
    return ranges, pages, {"arenaMapBytes": sum(sizes), "arenaMaps": len(sizes)}
