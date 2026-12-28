"""Check matched zero-peer captures and compare shallow sizes."""
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import sys

from ..accepts import report as costs
from ..report import require
from ..run import check

HERE = Path(__file__).parent
TRACE = HERE.parents[3] / "spec/vigil/traces/previous_peer.trace"
CASES = ((8, 4, 1), (1024, 0, 0), (1024, 4, 1), (1024, 4, 250), (1024, 1000, 1))


def schedule():
    for batch, cases in enumerate((CASES, reversed(CASES)), 1):
        for case in cases:
            for arm in (("stock", "clear") if batch == 1 else ("clear", "stock")):
                yield batch, *case, arm


def snapshot(s, slots):
    listening = int(slots > 0)
    for label in ("before", "after"):
        sockets = s[label]
        require(sockets == dict(listening=listening, established=0, other=0, duplicates=0)
                and all(type(v) is int for v in sockets.values()), "listener state")
    first, last = s["natural"]["collections"], s["collected"]["collections"]
    require(s["serverGC"] is True and len(first) == len(last) == 3 and last[2] >= first[2] + 2,
            "expected two full collections")
    groups, buffers = s["census"], s["buffers"]
    require(all(type(g[k]) is int and g[k] > 0 for g in groups.values() for k in ("count", "bytes"))
            and sum(g["bytes"] for g in groups.values()) == buffers["managedBytes"], "heap total")
    for key in ("bytes", "count"):
        require(sum(buffers[g][key] for g in ("pool", "wire", "other")) == groups["arrays"][key],
                "byte array census")
    require(buffers["wires"] == buffers["wire"]["count"] == 0 and
            not {"wire", "requests", "responses"}.intersection(groups), "exchange retained")
    for name, size in (("slots", 72), ("slotClosures", 40), ("acceptObjects", 392)):
        count = 2 * slots if name == "acceptObjects" else slots
        require(groups.get(name, {"count": 0, "bytes": 0}) == dict(count=count, bytes=size * slots), name)
    for name, size in (("operations", 96), ("eventArgs", 296)):
        queue = s["accepts"][name]
        require(queue["pending"] == queue["count"] == slots and
                queue["pendingBytes"] == queue["bytes"] == size * slots, "pending accepts")
    refs = s["previous"]
    require(all(type(n) is int and n >= 0 for n in refs.values()), "reference counts")
    require(refs["frames"] == slots and refs["peers"] == refs["pending"] == 0, "slot occupancy")
    require(refs["disposed"] + listening == refs["sockets"] == buffers["sockets"], "socket census")
    require(refs["holding"] == refs["previous"] <= min(slots, refs["disposed"])
            and refs["bytes"] == 112 * refs["previous"], "direct references")


def validate(pins, rows):
    artifacts = ("host/Http11.dll", "host/Store.dll", "host/Store.runtimeconfig.json", "reader/Reader.dll")
    require(set(pins) == {f"{arm}/{f}" for f in artifacts for arm in ("stock", "clear")}
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "artifact manifest")
    for f in artifacts[:3]:
        require((pins["stock/" + f] != pins["clear/" + f]) == (f == artifacts[0]), "host identity")
    for row, expected in zip(rows, schedule(), strict=True):
        require(tuple(row[k] for k in ("batch", "slots", "peers", "groups", "arm")) == expected, "order")
        _, slots, peers, groups, _ = expected
        if peers:
            check(row["load"]["peak"], peers)
            require(row["load"]["checked"] == 2000 and row["load"]["cpu_ns"] > 0, "load")
        else:
            require(row["load"] is None, "no traffic control")
        for phase in ("ready", "empty", "stopped"):
            snapshot(row[phase], 0 if phase == "stopped" else slots)
        require(row["ready"]["previous"]["previous"] == 0, "startup")
        limit = peers * groups + 1 if peers else 0
        require(row["empty"]["previous"]["previous"] <= limit, "more peers than accepted")


def trace(pins, rows):
    # Expectations come from the experiment design, never from the measured count.
    yield "-- Snapshot index only. No elapsed-time observations."
    for arm in ("stock", "clear"):
        yield f"-- {arm} Http11.dll sha256 {pins[arm + '/host/Http11.dll']}"
    for row in rows:
        if not row["peers"]:
            continue
        slots, arm = row["slots"], row["arm"]
        empty = row["empty"]
        queued = (empty["accepts"]["operations"]["pending"] == slots and
                  empty["previous"]["peers"] == 0)
        yield ""
        yield f'trace "{arm} round {row["batch"]}, {slots} slots, {row["groups"]} x {row["peers"]} peers"'
        yield "  from scenario 1 seed 0"
        yield "  expect " + ("violates no_previous" if arm == "stock" else "holds")
        yield f'  started({int(row["ready"]["previous"]["frames"] == slots)}) 0'
        yield f'  queued({int(queued)}) 1'
        yield f'  previous({empty["previous"]["holding"]}) 1'
        yield f'  stopped({row["stopped"]["previous"]["frames"]}) 2'


def read(root):
    with (root / "heap.jsonl").open() as stream:
        pins = json.loads(next(stream))
        rows = list(map(json.loads, stream))
    validate(pins, rows)
    return pins, rows


def heaps(rows):
    print("batch arm slots peers groups, bytes ready/empty/stopped, frames holding, disposed, pooled 8 KiB, callback nodes")
    for r in rows:
        s = r["empty"]
        print(r["batch"], r["arm"], r["slots"], r["peers"], r["groups"],
              *(r[k]["buffers"]["managedBytes"] for k in ("ready", "empty", "stopped")),
              s["previous"]["holding"], s["previous"]["disposed"], s["buffers"]["pool"]["count8192"],
              s["census"]["callbackNodes"]["count"])


def timing(root, pins):
    data = [json.loads(line) for line in (root / "timing.jsonl").read_text().splitlines()]
    costs.trials(data)
    if root != HERE:
        for path, digest in pins.items():
            require(sha256((root / path).read_bytes()).hexdigest() == digest, "changed diagnostic inputs")
        for label, arm in (("base", "stock"), ("four", "clear")):
            folder = root / arm / "ordinary"
            files = ("Store.dll", "Http11.dll", "Store.runtimeconfig.json")
            digest = sha256(b"".join((folder / f).read_bytes() for f in files)).hexdigest()
            require(digest == next(r["build"] for r in data if r["policy"] == label), "changed timing inputs")
            require(sha256((folder / "Http11.dll").read_bytes()).hexdigest() == pins[arm + "/host/Http11.dll"],
                    "different measured and diagnosed library")
    print("all GETs", sum(r["load"]["checked"] + r["load"]["warmup"] for r in data))
    for case in costs.timing.CASES:
        samples = [[costs.measures(r) for r in data if r["case"] == case and r["policy"] == arm]
                   for arm in ("base", "four", "repeat")]
        print(case, "CPU us/GET, PSS MiB, p99 us, GET/s")
        for arm, values in zip(("stock", "clear", "repeat"), samples, strict=True):
            print(arm, *(round(median(col), 2) for col in zip(*values)))
        for i, metric in enumerate(("CPU", "PSS", "p99")):
            triples = [(a[i], b[i], c[i]) for a, b, c in zip(*samples, strict=True)]
            changes = [200 * b / (a + c) - 100 for a, b, c in triples]
            print(metric, "paired %", [round(v, 2) for v in changes], "median", round(median(changes), 2),
                  "below both", sum(b < min(a, c) for a, b, c in triples),
                  "above both", sum(b > max(a, c) for a, b, c in triples))


if __name__ == "__main__":
    root = HERE if len(sys.argv) == 1 else Path(sys.argv[1])
    pins, rows = read(root)
    rendered = "\n".join(trace(pins, rows)) + "\n"
    if len(sys.argv) == 3:
        Path(sys.argv[2]).write_text(rendered)
    else:
        require(TRACE.read_text() == rendered, "trace differs from heap capture")
    heaps(rows)
    timing(root, pins)
