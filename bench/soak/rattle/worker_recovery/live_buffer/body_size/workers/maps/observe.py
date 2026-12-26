"""Reduce the diagnostic child's smaps to memory totals. Retain no addresses."""
from collections import Counter
from pathlib import Path
import re
from time import monotonic_ns

from .....report import require

KEYS = ("Size", "Rss", "Anonymous", "Private_Dirty", "AnonHugePages", "Swap")


def validate(t):
    require(t["Size"] > 0 and min(t.values()) >= 0 and
            t["AnonHugePages"] <= t["Anonymous"] <= t["Rss"] <= t["Size"]
            and t["Private_Dirty"] <= t["Rss"] and t["Swap"] <= t["Size"],
            "invalid mapping totals")


def groups(lines):
    pending = None
    for line in lines:
        fields = line.split()
        require(fields, "blank mapping line")
        if re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", fields[0]):
            require(pending is None and len(fields) >= 5, "incomplete mapping")
            pending = {}
            category = "unnamed" if len(fields) == 5 else "stack" if fields[5] == "[stack]" else "other"
        elif fields[0] == "VmFlags:":
            require(pending is not None and pending.keys() == set(KEYS), "incomplete fields")
            validate(pending)
            advice = {"hg", "nh"}.intersection(fields)
            require(len(advice) <= 1, "ambiguous advice")
            if category == "unnamed":
                category = next(iter(advice), "ordinary")
            yield category, pending
            pending = None
        elif fields[0][:-1] in KEYS:
            key = fields[0][:-1]
            require(pending is not None and key not in pending and len(fields) == 3
                    and fields[1].isdecimal() and fields[2] == "kB", "invalid memory field")
            pending[key] = int(fields[1])
    require(pending is None, "truncated mapping")


def measure(pid):
    begin = monotonic_ns()
    totals = {}
    with (Path("/proc") / str(pid) / "smaps").open() as src:
        for name, values in groups(src):
            counter = totals.setdefault(name, Counter())
            counter.update(values)
            counter["regions"] += 1
    return begin, monotonic_ns(), totals
