"""Compile private copies of the .NET 11 buffered server. Never patch the checkout."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.server.admission.probe import instrument, ROOT

HERE = Path(__file__).resolve().parent
CAS = "long observed = Interlocked.CompareExchange(ref _available, free - bytes, free);"
RETRY = "free = observed;"
VARIANTS = ("retry", "refuse", "stale")
GATE = """
public static class RetryGate
{
    public static readonly ManualResetEventSlim Paused = new(false);
    public static readonly ManualResetEventSlim Resume = new(false);
    public static int Attempts;
    public static bool ReleaseBetweenAttempts;
    public static readonly ManualResetEventSlim CompetitorReady = new(false), CompetitorGo = new(false);
    public static readonly ManualResetEventSlim Again = new(false), Retry = new(false);

    internal static void Snapshot(int bytes, long free)
    {
        if (bytes == 3)
        {
            Console.Error.WriteLine($"competitor {free}");
            if (ReleaseBetweenAttempts)
            {
                CompetitorReady.Set();
                if (!CompetitorGo.Wait(TimeSpan.FromSeconds(15))) throw new TimeoutException();
            }
            return;
        }
        if (bytes != 2) throw new InvalidOperationException();
        Console.Error.WriteLine($"snapshot {free}");
        int attempt = Interlocked.Increment(ref Attempts);
        if (attempt == 2 && ReleaseBetweenAttempts)
        {
            Again.Set();
            if (!Retry.Wait(TimeSpan.FromSeconds(15))) throw new TimeoutException();
        }
        if (attempt != 1) return;
        Paused.Set();
        if (!Resume.Wait(TimeSpan.FromSeconds(15)))
            throw new TimeoutException("Missing competing upload");
    }

    internal static void Result(int bytes, long observed)
    {
        if (bytes == 2) Console.Error.WriteLine($"observed {observed}");
    }
}
"""


def stage(work, variant, controlled):
    shutil.copy(ROOT / "global.json", work)
    lib = work / "src/csharp"
    ignore = shutil.ignore_patterns("bin", "obj")
    shutil.copytree(ROOT / "src/csharp", lib, ignore=ignore)
    budget = lib / "RequestBodyBudget.cs"
    if variant == "refuse":
        instrument(budget, [(RETRY, "return false;")])
    op = CAS
    if variant == "stale":
        op = "Interlocked.Exchange(ref _available, free - bytes); long observed = free;"
    if controlled:
        op = 'RetryGate.Snapshot(bytes, free);\n            ' + op + '\n            RetryGate.Result(bytes, observed);'
        with budget.open("a") as output:
            output.write(GATE)
    instrument(budget, [(CAS, op)])
    if controlled:
        project = work / "probe"
        project.mkdir()
        for file in ("Program.cs", "Probe.csproj"):
            shutil.copy(HERE / file, project)
    else:
        project = work / "tests/library/csharp"
        shutil.copytree(ROOT / "tests/library/csharp", project, ignore=ignore)
    build = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q",
                            f"-p:PathMap={work}=/src"], cwd=project, capture_output=True, text=True, timeout=180)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    return project / "bin/Release/net11.0"


def legacy():
    for variant in ("retry", "refuse"):
        with tempfile.TemporaryDirectory() as tmp:
            out = stage(Path(tmp), variant, False)
            result = subprocess.run(["dotnet", out / "Checks.dll", "body-budget"],
                                    timeout=90, text=True, capture_output=True)
            print(variant, result.returncode, result.stdout.strip(), result.stderr.strip(), flush=True)
            result.check_returncode()


def capture(path):
    with path.open("x") as log:
        for variant in VARIANTS:
            with tempfile.TemporaryDirectory() as tmp:
                out = stage(Path(tmp), variant, True)
                hashes = {name: hashlib.sha256((out / name).read_bytes()).hexdigest()
                          for name in ("Probe.dll", "Http11.dll")}
                for capacity in ([4, 5, 6, "release"] if variant == "retry" else [4, 5, 6]):
                    args = ["5", "release"] if capacity == "release" else [str(capacity)]
                    result = subprocess.run(["dotnet", out / "Probe.dll", *args],
                                            capture_output=True, text=True, timeout=60)
                    if result.returncode:
                        raise RuntimeError(f"{variant} {capacity}: {result.stdout} {result.stderr}")
                    row = dict(variant=variant, release=capacity == "release", hashes=hashes, wire=json.loads(result.stdout),
                               events=result.stderr.splitlines())
                    print(json.dumps(row), file=log, flush=True)


def violations(wire, release):
    """Compute the allowed public decision from independent live charges."""
    capacity = wire["capacity"]
    faults = []
    if wire["second"] != 100:
        raise ValueError("the competitor never acquired its three bytes")
    live = (0 if release else 3) + (2 if wire["first"] == 100 else 0)
    if live > capacity:
        faults.append("overbooked")
    if wire["first"] == 503 and capacity >= 3 + 2:
        faults.append("unnecessary refusal")
    if wire["remaining"] + live != capacity:
        faults.append("lost charge")
    if wire["final"] != capacity:
        faults.append("wrong refund")
    return faults


def replay(path):
    order = [(v, c) for v in VARIANTS for c in range(4, 7)]
    order.insert(3, ("retry", "release"))
    hashes = {}
    with path.open() as log:
        for (variant, capacity), line in zip(order, log, strict=True):
            row = json.loads(line)
            wire = row["wire"]
            release = capacity == "release"
            if row["release"] is not release:
                raise ValueError("wrong return schedule")
            if release:
                capacity = 5
            if (row["variant"], wire["capacity"]) != (variant, capacity):
                raise ValueError("wrong case order")
            if set(wire) != {"capacity", "first", "second", "remaining", "attempts", "calls", "final"} or any(
                    type(n) is not int for n in wire.values()):
                raise ValueError("missing or invalid wire observations")
            if set(row["hashes"]) != {"Probe.dll", "Http11.dll"} or not all(
                    re.fullmatch("[0-9a-f]{64}", digest) for digest in row["hashes"].values()):
                raise ValueError("invalid assembly hashes")
            if hashes.setdefault(variant, row["hashes"]) != row["hashes"]:
                raise ValueError("build changed within a series")
            if wire["first"] not in (100, 503) or wire["calls"] != 1 + (wire["first"] == 100):
                raise ValueError("wrong handler count or status")
            free = capacity - 3
            retry = variant == "retry" and free >= 2
            # The stale mutant reports success against its original balance.
            events = [f"snapshot {capacity}", f"observed {capacity if variant == 'stale' else free}"]
            events.insert(0 if release else 1, f"competitor {capacity}")
            if release:
                events += ["snapshot 2", "observed 5", "snapshot 5", "observed 5"]
            elif retry:
                events += [f"snapshot {free}", f"observed {free}"]
            if row["events"] != events or wire["attempts"] != 1 + retry + release:
                raise ValueError("unexpected comparison history")
            found = violations(wire, release)
            expected = []
            if variant == "refuse" and free >= 2:
                expected = ["unnecessary refusal"]
            if variant == "stale":
                expected = (["overbooked"] if free < 2 else []) + ["lost charge", "wrong refund"]
                if (wire["first"], wire["remaining"], wire["final"]) != (100, capacity - 2, capacity + 3):
                    raise ValueError("wrong stale debit")
            if found != expected:
                raise ValueError(f"{variant} {capacity}: expected {expected}, saw {found}")
            print(variant, "release" if release else capacity, wire["first"], wire["remaining"], wire["final"], found)
    if len({h["Http11.dll"] for h in hashes.values()}) != len(VARIANTS):
        raise ValueError("expected three different library builds")
    if len({h["Probe.dll"] for h in hashes.values()}) != 1:
        raise ValueError("application changed across variants")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--legacy", action="store_true")
    commands.add_argument("--keep", type=Path)
    commands.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.legacy:
        legacy()
    else:
        if args.keep:
            capture(args.keep)
        replay(args.keep or args.replay)
