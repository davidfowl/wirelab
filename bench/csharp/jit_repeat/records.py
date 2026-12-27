"""Match JIT records by method and both sizes, excluding ambiguous joins."""
from collections import Counter, defaultdict
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

from bench.csharp.early_tier.run import CLIENT, COUNT, WINDOWS
from bench.scale.kestrel.dated.report import require
from .capture import ORDER

HEADER = re.compile(r"\s*(\d+): JIT compiled (.+) \[(.+), IL size=(\d+), code size=(\d+)\]")
WATCH = "SocketWatch:Watch(SocketWatch+Batch)"
SESSION = "Wire:Session(System.Threading.CancellationTokenSource,System.Func`1[ServerApplication])"
LINE = "Wire:RequestLine(bool)"
WRITE = "WatchedStream+WriteSide:Try(byref,byref)"
FOCUS = {WATCH: 646, SESSION: 2793, LINE: 93, WRITE: 414}


def join(timings, summary, cuts):
    headers = defaultdict(list)
    for line in summary.decode().splitlines():
        match = HEADER.fullmatch(line)
        require(match, "summary entry")
        number, name, tier, il, size = match.groups()
        headers[name, int(il), int(size)].append((int(number), tier))
    require(len(cuts) == 3 and 0 < cuts[0] < cuts[1] < cuts[2] <= len(timings), "cuts")
    # A cut mid-row includes only the records already terminated by newline.
    require(timings.endswith(b"\n"), "partial CSV")
    positions = [timings[:cut].count(b"\n") - 1 for cut in cuts]
    observed, events = Counter(), defaultdict(list)
    for n, row in enumerate(csv.DictReader(timings.decode().splitlines()), 1):
        # Remove return and receiver suffixes, retaining the full argument list.
        name, sep, suffix = row["Method Name"].rpartition(")")
        require(sep and (not suffix or suffix.startswith(":")), "signature")
        name += sep
        il, size = int(row["IL Bytes"]), int(row["Executable Code Bytes"])
        key = name, il, size
        observed[key] += 1
        if name in FOCUS:
            require(FOCUS[name] == il and len(headers[key]) == 1, "ambiguous focus")
            _, tier = headers[key][0]
            cycles = int(row["Total Cycles"])
            require(cycles > 0 and size > 0, "missing cost")
            events[name].append((sum(n > end for end in positions), tier, size, cycles))
    require(observed == Counter({k: len(v) for k, v in headers.items()}), "unmatched records")
    require(events.keys() == FOCUS.keys(), "missing method")
    return positions, observed.total(), events


def read(folder, index, ids):
    root = folder / str(index)
    info = json.loads((root / "launch.json").read_text())
    require(info["arm"] == ORDER[index] and info["index"] == index and info["ids"] == ids
            and info["client"] == CLIENT, "server identity")
    for w, warm in zip(info["windows"], WINDOWS, strict=True):
        require(w["requests"] == COUNT and w["warm"] == warm and w["watch"] >= 2, "window")
    def raw(file, label):
        path = root / file
        data = path.read_bytes() if path.exists() else gzip.decompress((root / (file + ".gz")).read_bytes())
        require(sha256(data).hexdigest() == info[label], "diagnostic digest")
        return data
    return join(raw("time.csv", "csv"), raw("summary.txt", "summary"), info["cuts"])
