"""Observe backing objects on real .NET 11 socket reads in disposable builds."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tests.server.admission.probe import instrument

N = 64
ROUNDS = 4
METHODS = ("Fill", "ReadLineBytes", "RequestLine")
COUNTERS = ("calls", "suspended", "awaits", "migrated", "reused", "reusedMigrated", "errors")


def build(work, pooled):
    app = work / "probe"
    app.mkdir(parents=True)
    shutil.copy(ROOT / "global.json", work)
    shutil.copy(HERE / "Program.cs.in", app / "Program.cs")
    shutil.copy(HERE / "Probe.csproj", app)
    lib = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    source = (HERE / "Builders.cs.in").read_text()
    (lib / "Http11/Builders.cs").write_text(("" if pooled else "#define UNPOOLED\n") + source)
    instrument(lib / "Wire.cs", [("typeof(PoolingAsyncValueTaskMethodBuilder)", "typeof(TraceFill)"),
                                 ("typeof(PoolingAsyncValueTaskMethodBuilder<>)", "typeof(TraceLine<>)")])
    instrument(lib / "Server.cs", [("typeof(PoolingAsyncValueTaskMethodBuilder<>)", "typeof(TraceRequest<>)")])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q",
                    f"-p:PathMap={work}=/src"], check=True, cwd=app, timeout=240)
    out = app / "bin/Release/net11.0"
    hashes = {n: hashlib.sha256((out / n).read_bytes()).hexdigest() for n in ("Probe.dll", "Http11.dll")}
    return out / "Probe.dll", hashes


def cases():
    for index in range(ROUNDS):
        for slot, (schedule, peers) in enumerate([("whole", 1), ("split", 1), ("whole", 8), ("split", 8)]):
            for pooled in ((True, False) if (index + slot) % 2 == 0 else (False, True)):
                yield index, schedule, peers, pooled


def capture(path):
    with tempfile.TemporaryDirectory() as tmp, path.open("x") as out:
        builds = {p: build(Path(tmp) / str(p), p) for p in (True, False)}
        # Keep exactly one consumer binary despite rebuilding the reference assembly.
        app, hashes = builds[True]
        control, other = builds[False]
        shutil.copyfile(app, control)
        other["Probe.dll"] = hashlib.sha256(control.read_bytes()).hexdigest()
        for case in cases():
            index, schedule, peers, pooled = case
            app, hashes = builds[pooled]
            raw = subprocess.check_output(["dotnet", app, schedule, str(peers), str(N)], text=True, timeout=90)
            row = dict(round=index, pooled=pooled, hashes=hashes, observed=json.loads(raw))
            print(json.dumps(row), file=out, flush=True)
            verify(row, case)


def verify(row, case):
    index, schedule, peers, pooled = case
    data = row["observed"]
    if row["pooled"] is not pooled or type(row["round"]) is not int or row["round"] != index:
        raise ValueError("wrong launch order")
    total = N * peers
    if data["schedule"] != schedule or any(type(data[k]) is not int or data[k] != n for k, n in
            [("connections", peers), ("requests", total), ("handlers", total)]):
        raise ValueError("wrong workload or incomplete replies")
    elapsed = data["clientElapsedMs"]
    if type(elapsed) not in (float, int) or not math.isfinite(elapsed) or elapsed <= 0:
        raise ValueError("invalid client duration")
    stats = data["stats"]
    if set(stats) != set(METHODS):
        raise ValueError("missing method")
    for method, item in stats.items():
        if set(item) != set(COUNTERS) or any(type(n) is not int or n < 0 for n in item.values()):
            raise ValueError("invalid counter")
        calls, suspended, awaits, migrated, reused, both, errors = (item[key] for key in COUNTERS)
        # A start line, Host, empty line and a final Connection field.
        if (calls < total if method == "Fill" else calls != 3 * total + peers):
            raise ValueError(f"incorrect {method} call count: {calls}")
        # Each server has already begun a pending read before the clients start.
        if method != "ReadLineBytes" and suspended < peers:
            raise ValueError("missing initial suspension")
        if errors or suspended > calls or awaits < suspended or bool(awaits) != bool(suspended):
            raise ValueError("invalid suspension count")
        if both > min(reused, migrated) or reused + migrated - both > suspended:
            raise ValueError("impossible overlap")
        if reused and (not pooled or reused >= suspended):
            raise ValueError("reuse without a previous pooled backing object")

    # ServeConnectionAsync supplies no idle slot, so #157's recovery
    # read is unreachable here. A child may finish before its parent
    # registers an await, but a parent cannot wait on a synchronous child.
    fill, line, request = (stats[name] for name in METHODS)
    if fill["awaits"] != fill["suspended"]:
        raise ValueError("multiple awaits in one Fill")
    # Each nonpipelined GET starts with a Fill. Every successful read
    # delivers at least one byte, even under arbitrary TCP segmentation.
    wire = sum(len(f"GET /{peer}/{n} HTTP/1.1\r\nHost: example.org\r\n\r\n")
               for peer in range(peers) for n in range(N)) + peers * len("Connection: close\r\n")
    if fill["calls"] > wire:
        raise ValueError("more fills than input bytes")
    # The peers' initial direct reads cannot also serve as nested refills.
    if line["awaits"] > min(fill["calls"] - total, fill["suspended"] - peers):
        raise ValueError("field refill without a child read")
    # Each request has at most one direct Fill, on its start line. Each
    # suspended ReadLineBytes can supply at most one other parent await.
    direct = min(total, fill["suspended"] - line["awaits"])
    if request["awaits"] > direct + line["suspended"]:
        raise ValueError("parent suspended without a pending read")
    for counter in (fill, request):
        if counter["reused"] > counter["suspended"] - peers:
            raise ValueError("reused a still-pending initial read")
    if request["awaits"] - request["suspended"] > min(direct, line["suspended"]):
        raise ValueError("second parent await requires both a direct read and a suspended line")


def replay(path):
    builds, groups = {}, {}
    with path.open() as source:
        for line, case in zip(source, cases(), strict=True):
            row = json.loads(line)
            verify(row, case)
            _, schedule, peers, pooled = case
            hashes = row["hashes"]
            if set(hashes) != {"Probe.dll", "Http11.dll"} or any(
                    len(h) != 64 or bytes.fromhex(h).hex() != h for h in hashes.values()):
                raise ValueError("invalid build")
            if builds.setdefault(pooled, hashes) != hashes:
                raise ValueError("build changed between launches")
            for method in METHODS:
                item = row["observed"]["stats"][method]
                sums = groups.setdefault((schedule, peers, pooled, method), dict.fromkeys(COUNTERS, 0))
                for k in COUNTERS:
                    sums[k] += item[k]
    if builds[True]["Probe.dll"] != builds[False]["Probe.dll"]:
        raise ValueError("consumer changed")
    if builds[True]["Http11.dll"] == builds[False]["Http11.dll"]:
        raise ValueError("missing control library")
    print("schedule connections pooled method", *COUNTERS)
    for key, counts in sorted(groups.items()):
        print(*key, *(counts[k] for k in COUNTERS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--keep", type=Path)
    commands.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.keep:
        capture(args.keep)
    replay(args.keep or args.replay)
