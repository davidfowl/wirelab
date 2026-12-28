"""Compare the exact surviving peer ordinals to the last assignment per slot."""
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import subprocess
import sys

from . import probe, report
from ...report import require

HERE = Path(__file__).parent
BUDGETS = (8, 128, 1024)


def schedule():
    for n in BUDGETS:
        for engine in probe.ENGINES:
            for arm in probe.ARMS:
                yield 1, n, 4, 250, engine, arm


def pins(root):
    return {f"{arm}/{name}": sha256((root / arm / name).read_bytes()).hexdigest()
            for arm in probe.ARMS for name in probe.FILES[2:]}


def collect(root):
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("require assertions and four processors")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unset GC overrides")
    identities = pins(root)
    with (root / "indexed.jsonl").open("x") as out:
        print(json.dumps(identities), file=out, flush=True)
        for case in schedule():
            print(*case, flush=True)
            row = probe.capture(root, *case)
            # The same visit sequence must be reported at each later collection.
            visits = row["empty"]["visits"]
            for s in (row["load"]["active"], row["stopped"]):
                require(s.pop("visits") == visits[:s["total"]], "history changed")
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
        require(identities == pins(root), "binaries changed")


def latest(visits):
    last = {slot: i for i, slot in enumerate(visits)}
    return [last[slot] for slot in sorted(last)]


def compare(row, predicted):
    observed = {i for i, flag in enumerate(row["empty"]["mask"]) if flag == "1"}
    current = set(predicted)
    return len(current - observed), len(observed - current)


def replay(root):
    with (root / "indexed.jsonl").open() as stream:
        identities = json.loads(next(stream))
        rows = list(map(json.loads, stream))
    require(set(identities) == {f"{a}/{f}" for a in probe.ARMS for f in probe.FILES[2:]}
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in identities.values()), "manifest")
    require(identities["stock/Probe"] != identities["clear/Probe"] and
            identities["stock/weak/Http11.dll"] != identities["clear/weak/Http11.dll"], "different probes")
    if root != HERE:
        require(identities == pins(root), "indexed artifacts")
    lines = []
    for r, case in zip(rows, schedule(), strict=True):
        require(tuple(r[k] for k in ("batch", "slots", "peers", "groups", "engine", "arm")) == case, "order")
        visits = r["empty"]["visits"]
        require(len(visits) == 1001 and all(type(i) is int and 0 <= i < r["slots"] for i in visits), "visits")
        require(r["load"]["checked"] == 2000, "GET total")
        gc = report.sample(r["ready"], None, 0)
        for sample, count, peers in ((r["load"]["active"], 5, 4), (r["empty"], 1001, 0), (r["stopped"], 1001, 0)):
            gc = report.sample(sample, gc, count, peers, int(sample is not r["stopped"]))
            require(count == sample["total"] == len(sample["mask"]) and not set(sample["mask"]) - set("01")
                    and sample["mask"].count("1") == sample["alive"] >= peers, "weak target count")
        require(r["load"]["active"]["mask"][1:] == "1111", "active peers disappeared")
        require(all(b <= a for a, b in zip(r["empty"]["mask"], r["stopped"]["mask"], strict=True)),
                "socket reappeared after stop")
        lines.append(" ".join(map(str, [r["slots"], *visits])))
    results = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Slots.lean"],
                                      input="\n".join(lines) + "\n", text=True, timeout=120)
    print("budget engine arm, last assignments, alive at drain, last missing, older alive, alive after stop")
    for r, line in zip(rows, results.splitlines(), strict=True):
        predicted = list(map(int, line.split()))
        require(predicted == latest(r["empty"]["visits"]), "Lean and Python differ")
        print(r["slots"], r["engine"], r["arm"], len(predicted), r["empty"]["alive"],
              *compare(r, predicted), r["stopped"]["alive"])


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["--capture"]:
        collect(Path(sys.argv[2]).resolve())
    else:
        replay(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
