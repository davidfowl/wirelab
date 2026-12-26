"""Compare .NET 11 response write suspensions with the pooled and stock builders."""
import argparse
import hashlib
from itertools import product
import json
import math
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tests.server.admission.probe import instrument

N = 16
COUNTERS = ("calls", "suspended", "awaits", "migrated", "reused", "reusedMigrated", "errors")


def cases():
    workloads = list(product((3, 65536), (0, 8), (1, 4)))
    for index in range(4):
        for slot, work in enumerate(workloads if index in (0, 2) else reversed(workloads)):
            for pooled in ((True, False) if (slot + index // 2) % 2 else (False, True)):
                yield index, *work, pooled


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(root, pooled):
    app = root / "probe"
    app.mkdir(parents=True)
    shutil.copy(ROOT / "global.json", root)
    shutil.copy(HERE.parent / "pool-observation/Probe.csproj", app)
    shutil.copy(HERE / "Program.cs.in", app / "Program.cs")
    lib = root / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    prefix = "" if pooled else "#define UNPOOLED\n"
    (lib / "Http11/Builders.cs").write_text(prefix + (HERE / "Builders.cs.in").read_text())
    site = "        Check();\n        await destination.WriteAsync(bytes, Token);"
    # Instrument the transport write only. SendAsync has its own pooled builder.
    method = ("[AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder))]\n"
              "    internal async ValueTask WriteAsync(Stream destination, ReadOnlyMemory<byte> bytes)")
    instrument(lib / "HttpResponseBody.cs", [
        (method, method.replace("PoolingAsyncValueTaskMethodBuilder", "TraceWrite")),
        (site, "        WriteStats.Next(bytes.Length);\n" + site)])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q",
                    f"-p:PathMap={root}=/src"], cwd=app, timeout=240, check=True)
    return app / "bin/Release/net11.0"


def verify(row, case):
    index, size, delay, peers, pooled = case
    obs = row["observed"]
    total = N * peers
    if row["pooled"] is not pooled or type(row["round"]) is not int or row["round"] != index:
        raise ValueError("wrong pair order")
    hashes = row["hashes"]
    if set(hashes) != {"Probe.dll", "Http11.dll"} or any(
            not re.fullmatch("[0-9a-f]{64}", h) for h in hashes.values()):
        raise ValueError("invalid build hashes")
    expected = dict(size=size, delayMs=delay, connections=peers, rounds=N, requests=total, handlers=total)
    if any(type(obs[k]) is not int or obs[k] != v for k, v in expected.items()):
        raise ValueError("incomplete workload")
    if any(type(obs[k]) not in (int, float) or not math.isfinite(obs[k]) or obs[k] <= 0
           for k in ("clientElapsedMs", "p99Ms")) or obs["p99Ms"] > obs["clientElapsedMs"]:
        raise ValueError("invalid duration")
    if (type(obs["cpuMs"]) not in (float, int) or not math.isfinite(obs["cpuMs"]) or obs["cpuMs"] < 0
            or any(type(obs[k]) is not int or obs[k] <= 0 for k in ("peakBytes", "allocatedBytes"))):
        raise ValueError("invalid process counters")
    if set(obs["stats"]) != {"head", "body"}:
        raise ValueError("expected both write categories")
    suspended = reused = 0
    for kind, item in obs["stats"].items():
        if set(item) != set(COUNTERS) or any(type(n) is not int or n < 0 for n in item.values()):
            raise ValueError("invalid observer counters")
        calls, pending, awaits, moved, seen, joint, errors = (item[k] for k in COUNTERS)
        if calls != (total if kind == "head" or size == 65536 else 0):
            raise ValueError("wrong write count")
        if errors or awaits != pending or pending > calls:
            raise ValueError("invalid suspension count")
        if joint > min(moved, seen) or moved + seen - joint > pending:
            raise ValueError("impossible migration and reuse intersection")
        suspended += pending
        reused += seen
    if reused and (not pooled or reused >= suspended):
        raise ValueError("reuse requires a prior pooled suspension")


def capture(path):
    if path.resolve().is_relative_to(ROOT):
        raise ValueError("capture outside the checkout")
    with tempfile.TemporaryDirectory() as temp:
        builds = {p: build(Path(temp) / str(p), p) for p in (True, False)}
        shutil.copyfile(builds[True] / "Probe.dll", builds[False] / "Probe.dll")
        with path.open("x") as output:
            for case in cases():
                index, size, delay, peers, pooled = case
                folder = builds[pooled]
                files = {f: digest(folder / f) for f in ("Probe.dll", "Http11.dll")}
                raw = subprocess.check_output(["dotnet", folder / "Probe.dll", str(size), str(delay),
                                               str(peers), str(N)], text=True, timeout=90)
                row = dict(round=index, pooled=pooled, hashes=files, observed=json.loads(raw))
                print(json.dumps(row, separators=(",", ":")), file=output, flush=True)
                verify(row, case)


def prove(rows):
    source = [(HERE / "Overlap.lean").read_text()]
    count = 0
    for row in rows:
        for item in row["observed"]["stats"].values():
            values = [item[k] for k in ("suspended", "migrated", "reused", "reusedMigrated")]
            if any(type(v) is not int or v < 0 for v in values):
                raise ValueError("expected natural numbers")
            args = " ".join(map(str, values))
            source.append(f"example : WritePool.Table {args} := WritePool.checked {args}" + " (by decide)" * 3)
            count += 1
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "Verify.lean").write_text("\n".join(source) + "\n")
        result = subprocess.run(["lean", "Verify.lean"], cwd=tmp, timeout=120,
                                capture_output=True, text=True)
        if result.returncode or "sorry" in result.stdout or "'WritePool.feasible'" not in result.stdout:
            raise ValueError(result.stdout + result.stderr)
    return count


def replay(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    builds = {}
    for row, case in zip(rows, cases(), strict=True):
        verify(row, case)
        hashes = row["hashes"]
        if builds.setdefault(row["pooled"], hashes) != hashes:
            raise ValueError("build changed between launches")
    if (builds[True]["Probe.dll"] != builds[False]["Probe.dll"] or
            builds[True]["Http11.dll"] == builds[False]["Http11.dll"]):
        raise ValueError("expected one consumer and two library builds")
    for size, delay, peers, pooled in product((3, 65536), (0, 8), (1, 4), (True, False)):
        group = [row["observed"] for row in rows if row["pooled"] == pooled and
                 tuple(row["observed"][k] for k in ("size", "delayMs", "connections")) == (size, delay, peers)]
        print(size, delay, peers, "pooled" if pooled else "control",
              "median p99 ms", round(median(o["p99Ms"] for o in group), 3))
        print("median process CPU ms, allocated B, peak MiB, client replies/s",
              median(o["cpuMs"] for o in group), median(o["allocatedBytes"] for o in group),
              round(median(o["peakBytes"] for o in group) / 2**20, 2),
              round(median(o["requests"] * 1000 / o["clientElapsedMs"] for o in group)))
        for kind in ("head", "body"):
            totals = [sum(o["stats"][kind][k] for o in group) for k in COUNTERS]
            if totals[0]:
                print(kind, *totals)
    return rows


def compare(captures):
    """Compare validated, identically ordered launches across fresh builds."""
    baseline, *rest = captures
    for index, rows in enumerate(rest, 1):
        if rows in captures[:index]:
            raise ValueError("duplicate capture")
        if any(a["hashes"] != b["hashes"] for a, b in zip(baseline, rows, strict=True)):
            raise ValueError("builds differ across captures")
    for pooled in (True, False):
        for size, kind in ((3, "head"), (65536, "head"), (65536, "body")):
            group = [r["observed"]["stats"][kind] for rows in captures for r in rows
                     if r["pooled"] == pooled and r["observed"]["size"] == size]
            print("combined", "pooled" if pooled else "control", size, kind,
                  {k: sum(item[k] for item in group) for k in COUNTERS})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--replay", type=Path, nargs="+", help="check one capture or compare matching builds")
    args = parser.parse_args()
    if args.capture:
        capture(args.capture)
    captures = [replay(path) for path in (args.replay or [args.capture])]
    if len(captures) > 1:
        compare(captures)
    print("Lean checked", sum(prove(rows) for rows in captures), "counter tables")
