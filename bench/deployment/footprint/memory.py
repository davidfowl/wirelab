"""Attribute PSS only where the Linux and ClrMD ranges agree. All sizes in KiB."""
from collections import Counter
from pathlib import Path
import re

from bench.csharp.idle_buffers.resident import RUNTIME


def category(name):
    name = name.removesuffix(" (deleted)")
    file = name.split("/")[-1]
    if name == "/memfd:doublemapper":
        return "codeMaps"
    if file == "libclrjit.so":
        return "compiler"
    if file in RUNTIME or file == "dotnet":
        return "runtime"
    if file.endswith(".dll"):
        return "assemblies"
    if file == "Store":
        return "image"
    if name.startswith("/"):
        return "files"
    return "other"


def mappings(lines):
    ranges, pages = [], []
    for line in lines:
        if re.match("^[a-f0-9]+-", line):
            fields = line.split(maxsplit=5)
            start, end = (int(x, 16) for x in fields[0].split("-"))
            if start >= end or (ranges and start < ranges[-1][1]) or len(ranges) != len(pages):
                raise ValueError("incomplete or overlapping maps")
            ranges.append((start, end))
            name = fields[5].strip() if len(fields) == 6 else ""
        if line.startswith("Pss:"):
            _, amount, unit = line.split()
            if not ranges or len(ranges) != len(pages) + 1 or unit != "kB" or not amount.isdecimal():
                raise ValueError("invalid mapping PSS")
            pages.append((category(name), int(amount)))
    if not ranges or len(ranges) != len(pages):
        raise ValueError("missing maps")
    return ranges, pages


def bounds(size, pss, overlap):
    # Either all the shared/resident pages are inside the range, or as
    # many as possible are outside. Each mapping's PSS rounds down to KiB.
    if not 0 <= overlap <= size or not 0 <= pss * 1024 <= size:
        raise ValueError("impossible overlap")
    return max(0, pss - (size - overlap + 1023) // 1024), min(pss, (overlap + 1023) // 1024)


def split(ranges, pages, diagnostic):
    parts = Counter()
    for kind, pss in pages:
        parts[kind] += pss
    if diagnostic is None:
        return dict(parts=parts)
    result = dict(parts=parts, matched=0, gcUncertain=0, codeLow=0, codeHigh=0)
    seen = set()
    for row in diagnostic.pop("overlaps"):
        i = row["i"]
        if i in seen or not 0 <= i < len(ranges):
            raise ValueError("invalid mapping index")
        seen.add(i)
        kind, pss = pages[i]
        size = ranges[i][1] - ranges[i][0]
        gc, code, threads = row["gc"], row["code"], row["threads"]
        if sum(bool(n) for n in (gc, code, threads)) != 1:
            raise ValueError("ambiguous mapping")
        if threads:
            parts[kind] -= pss
            parts["stackMaps"] += pss
            result["matched"] += threads
        if gc:
            lo, hi = bounds(size, pss, gc)
            parts[kind] -= lo
            parts["gcLow"] += lo
            result["gcUncertain"] += hi - lo
        if code:
            lo, hi = bounds(size, pss, code)
            result["codeLow"] += lo
            result["codeHigh"] += hi
    return dict(result, **diagnostic)


def snapshot(pid):
    with Path(f"/proc/{pid}/smaps").open() as stream:
        return mappings(stream)
