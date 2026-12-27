"""Compare the paired orders with the existing scale checks and CPU gate."""
import json
from pathlib import Path
import sys

from bench.csharp.buffered_head import report as windows
from bench.csharp.buffered_head.check import amounts, check, load, require
from bench.csharp.jit_quiet.report import verify
from bench.csharp.stack_pair.control import expected
from bench.csharp.stack_pair.report import RULE, gates
from bench.scale.copy_path import report as scale
from .run import ORDER


def report(folder):
    pin = scale.read("trials.jsonl")[0]["hashes"]
    manifest = {name: value for value, name in
                (line.split() for line in (folder / "manifest").read_text().splitlines())}
    scale.require(manifest["local/Http11.dll"] != manifest["stock/Http11.dll"], "same library")
    config = scale.configs()["on"]
    checks, quotas, seen = [], [], set()
    print("order arm server_us client_us client_wait_us jit_us p99_us GET/s peak_PSS_KiB")
    for trial, order in enumerate([ORDER, ORDER[::-1]], 1):
        times = {name: [] for name in order}
        rows = map(json.loads, (folder / f"{trial}.jsonl").read_text().splitlines())
        for name, row in zip(order, rows, strict=True):
            net = name != "nginx"
            arm = name if net else "stock"
            ids = {**pin, "Store.dll": manifest["stock/Store.dll"], "Http11.dll": manifest[arm + "/Http11.dll"]}
            scale.require(row["hashes"] == ids and row["trial"] == trial and
                          row["label"] == ("csharp" if net else "on") and
                          row["config"] == (None if net else config), "identity")
            n = scale.COUNT
            scale.require(row["requests"] == n and row["warmup"] == scale.WARM and
                          (row["watch"] >= 2 if net else row["watch"] == 0), "case")
            quotas.append(([100 if net else 1000, n, row["dials"]], True))
            server, client = row["server"], row["client"]
            for side in (server, client):
                scale.scheduler(side)
            stamp = server["cpu_ns"], client["cpu_ns"], row["wall_ns"]
            scale.require(stamp not in seen and 0 < row["p50_us"] <= row["p99_us"] <= stamp[2] / 1000 and
                          len(row["pss_kib"]) >= 2 and min(row["pss_kib"]) > 0, "sample")
            seen.add(stamp)
            times[name].append(stamp[0])
            ns = [*stamp[:2], sum(client["wait_ns"].values()), server["groups_ns"].get("jit", 0)]
            print(trial, name, *(round(x / n / 1000, 2) for x in ns), row["p99_us"],
                  round(n * 1e9 / stamp[2]), max(row["pss_kib"]))
        for ref in ("stock", "nginx"):
            passed = gates(times["local"], times[ref])
            checks.append((times["local"] + times[ref], passed))
            print("local beats", ref, passed)
    verify(RULE, checks)
    verify(scale.HERE / "Replacement.lean", quotas)

    lines = (folder / "controls.txt").read_text().splitlines()
    require(lines == [s for arm in ("stock", "local", "early") for s in (arm, *expected("stock"))],
            "nonzero offset or suspended send")
    rows = load(folder / "trials.jsonl")
    held = load(folder / "held.jsonl")
    split = load(folder / "split.jsonl")
    previous, _ = check()
    for row, name in zip(split, ("stock", "early"), strict=True):
        require(row["arm"] == name and row["check"] == previous["check"], "split identity")
        require(amounts(row) == amounts(previous), "split result")
    require(rows[0]["ids"]["stock"] == manifest["stock/Http11.dll"], "changed stock")
    halves = windows.validate(rows, held, split)
    brackets, decisions, interiors = [], [], []
    for row in rows:
        for w in row["windows"]:
            for point in w["points"]:
                fields = [w["span"], w["wall_ns"], point["before"], point["after"]]
                interiors.append((fields, windows.inside(w["span"], w["wall_ns"], point)))
            fields = [w[s][k] for s in ("go", "done") for k in windows.outer.COUNTERS]
            brackets.append((fields, windows.inner.quiet(w)))
            ns = [w[s]["cpu_ns"] for s in ("server", "client")]
            ns.append(sum(w["client"]["wait_ns"].values()))
            print(row["arm"], "server, client, client wait µs", [round(v / w["requests"] / 1000, 2) for v in ns],
                  "quiet", windows.inner.quiet(w), "observed", windows.progress(w))
    for half in halves:
        for i, (stock, reader, passed) in enumerate(windows.timing.compare(half)):
            decisions.append((reader + stock, passed))
            print(("first", "later", "cumulative")[i], "gate", passed,
                  "stock", stock, "reader", reader)
    verify(windows.HERE / "Interior.lean", interiors)
    verify(windows.outer.HERE / "Quiet.lean", brackets)
    verify(RULE, decisions)


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
