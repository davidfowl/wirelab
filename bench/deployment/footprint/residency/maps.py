"""One Native AOT smaps reading. Keep only per-category PSS (KiB) and a map count."""
from pathlib import Path
import re

from ..ledger.maps import classify

PARTS = ("mainHeap", "arenaShape", "image", "files", "other")
# The shared classifier recognizes Store. Include the diagnostic host's
# mappings in the same group, including any deleted executable mappings.
PROBE = re.compile(r"/Probe(?=(?: \(deleted\))?$)")


def validate(d):
    if not isinstance(d, dict) or set(d) != {*PARTS, "total", "arenaMaps"}:
        raise ValueError("unexpected residency fields")
    if any(type(value) is not int or value < 0 for value in d.values()):
        raise ValueError("invalid residency value")
    if not d["image"] or d["total"] != sum(d[key] for key in PARTS):
        raise ValueError("missing executable or inconsistent PSS")
    if d["arenaMaps"] < sum(d[key] > 0 for key in ("mainHeap", "arenaShape")):
        raise ValueError("missing heap mappings")


def snapshot(pid):
    lines = Path(f"/proc/{pid}/smaps").read_text().splitlines()
    ranges, pages = classify([PROBE.sub("/Store", line) for line in lines])
    data = dict.fromkeys((*PARTS, "total", "arenaMaps"), 0)
    for (start, end), (kind, pss) in zip(ranges, pages, strict=True):
        if pss * 1024 > end - start:
            raise ValueError("PSS exceeds mapping size")
        # As in ledger.snapshot, arenaMaps includes [heap]. Shape is a
        # heuristic. Unassigned PSS includes stack and anonymous mappings.
        if kind in ("mainHeap", "arenaShape"):
            data["arenaMaps"] += 1
        elif kind in ("runtime", "compiler", "assemblies"):
            kind = "files"
        elif kind == "codeMaps":
            kind = "other"
        data[kind] += pss
        data["total"] += pss
    validate(data)
    return data
