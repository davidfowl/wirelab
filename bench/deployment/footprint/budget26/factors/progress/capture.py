"""One server trace and three independent client clocks per process."""
import json
import os
from pathlib import Path
import re
import resource
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ....report import require
from ....residency.pauses import capture as gc, trace
from ....residency.progress import capture as entry
from ... import run as budget
from ..inputs import STORE, compiler_input
from ..run import GROUPS, PEERS, WAVES, PAYLOAD, base, key, pace, settings

HERE = Path(__file__).parent
NAMES = ("stock", "library")
SIZE = PEERS * (WAVES + 2)


def schedule():
    for batch, arm in gc.schedule():
        yield batch, "stock" if arm == "stock" else "library2"


def validate(pins, archived=False):
    with (HERE.parent / "trials.jsonl").open() as log:
        prior = json.loads(next(log))
    with Path(gc.__file__).with_name("trials.jsonl").open() as log:
        reader = json.loads(next(log))
    expected = {k: prior[k] for k in ("client", "stock/Http11.dll", "library/Http11.dll")}
    expected.update({k: reader[k] for k in gc.FILES if k.startswith("reader/")})
    require(pins.keys() == expected.keys() | {"stock/Store", "library/Store", "Store.dll"}, "inputs")
    # The Go compiler and portable PDBs can embed build directories.
    changed = {k for k in expected if pins[k] != expected[k]}
    require(not changed or (not archived and changed <= {"client", "reader/Reader.dll"}),
            "client, reader or library changed")
    require(all(re.fullmatch("[0-9a-f]{64}", h) for h in pins.values())
            and len(set(pins.values())) == len(pins), "distinct SHA256 pins")
    return sorted(changed)


def artifacts(root):
    pins = {k: base.digest(root / k) for k in gc.FILES if k.startswith("reader/")}
    pins["client"] = base.digest(root / "client")
    for name in NAMES:
        tree = (root / f"{name}-tree").resolve(strict=True)
        project = tree / STORE
        pins[name + "/Http11.dll"] = base.digest(compiler_input(tree))
        host = base.digest(project / "obj/Release/net11.0/linux-x64/Store.dll")
        require(host == pins.setdefault("Store.dll", host), "different application inputs")
        binary = base.digest(project / "bin/Release/net11.0/linux-x64/native/Store")
        require(binary == base.digest(root / name / "Store"), "published binary")
        pins[name + "/Store"] = binary
    validate(pins)
    return pins


def relative(events, origin):
    return dict(events, intervals=[[a - origin, b - origin] for a, b in events["intervals"]],
                starts=[[t - origin, d, why] for t, d, why in events["starts"]])


def summarize(pairs, stamps):
    require(len(stamps) == SIZE * GROUPS and len(pairs) == GROUPS, "group count")
    origin = pairs[0][0]["sample_times"][0]
    groups = []
    previous = 0
    for i, (row, raw) in enumerate(pairs):
        marks = stamps[i * SIZE:(i + 1) * SIZE]
        require(previous < min(marks), "group order")
        previous = max(marks)
        row["offset"] = row["sample_times"][0] - origin
        entry.summarize(row, raw, marks)
        groups.append(row)
    return groups, origin


def launch(root, arm, pins):
    name = key(arm, False)
    cmd = ["env", *(f"{k}={v}" for k, v in settings(arm).items()), root / name, str(base.PORT), "1024"]
    with base.port_lock(base.PORT), base.run.child(cmd) as proc, TemporaryDirectory() as work:
        base.run.ready(proc)
        config = budget.config(proc)
        ids = base.identity(proc.pid)
        binary = base.digest(Path(f"/proc/{proc.pid}/exe"))
        require(len(ids) == 1 and binary == pins[name], "server identity")
        base.store(base.PORT, PAYLOAD)
        with trace.record(proc, Path(work)) as path:
            pairs = [gc.traffic(root, proc, ids) for _ in range(GROUPS)]
            left = gc.clock()
            base.run.counters(proc, "collect")
            right = gc.clock()
        events = trace.read(root / "reader/Reader.dll", path)
        proc.stdin.write("entries\n")
        proc.stdin.flush()
        stamps = list(map(int, base.run.line(proc).split(",")))
    groups, origin = summarize(pairs, stamps)
    return dict(binary=binary, config=config, groups=groups, events=relative(events, origin),
                calibration=[left - origin, right - origin])


def capture(root):
    require(__debug__ and os.sched_getaffinity(0) == pace.SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "4", "four server CPUs and assertions")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD",
                                         "DOTNET_EVENTPIPE")) for k in os.environ), "runtime overrides")
    pins = artifacts(root)
    with ((root / "trials.jsonl").open("x") as log, patch.object(entry, "WAVES", WAVES),
          patch.object(gc, "WAVES", WAVES), patch.object(pace.clocks, "WAVES", WAVES)):
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm in schedule():
            print(batch, arm, flush=True)
            row = dict(batch=batch, arm=arm, **launch(root, arm, pins))
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    require(artifacts(root) == pins, "inputs changed during measurement")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve())
