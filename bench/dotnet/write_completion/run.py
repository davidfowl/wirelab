"""Compare a synchronous response write branch with the current async method."""
import argparse
import csv
from statistics import median
from pathlib import Path
import shutil
import subprocess
import tempfile

from bench.dotnet.absolute import run
from bench.dotnet.header_capacity.single import run as paired

HERE = Path(__file__).resolve().parent
FILE = "HttpResponseBody.cs"
STOCK = """    [AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder))]
    internal async ValueTask WriteAsync(Stream destination, ReadOnlyMemory<byte> bytes)
    {
        Check();
        await destination.WriteAsync(bytes, Token);
        Check();
    }
"""
FAULTS = {
    "status": ("Result = FailedAsync(error);", "Result = ValueTask.FromException(error);",
               "Wrong leading cancellation status"),
    # Preserve the eventual exception but turn cancellation into a fault
    # only for writes that outlive the synchronous part of the call.
    "pending_status": ("Result = deadline.FinishAsync(pending);", """var original = deadline.FinishAsync(pending);
                    if (original.IsCompleted) { Result = original; return; }
                    var proxy = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                    Result = new ValueTask(proxy.Task);
                    _ = Forward(original, proxy);
                    static async Task Forward(ValueTask source, TaskCompletionSource target)
                    {
                        try { await source; target.SetResult(); }
                        catch (Exception error) { target.SetException(error); }
                    }""", "Wrong completed operation status"),
    "consume": ("                pending.GetAwaiter().GetResult();", "", "Skipped GetResult"),
    "trailing": ("                deadline.Check();\n            }", "            }", "Missing trailing check"),
    "context": ("builder.Start(ref operation);", "operation.MoveNext();", "Context not restored"),
}


def candidate(source, fault=None):
    body = (HERE / "Candidate.cs.in").read_text()
    if fault:
        old, new, _ = FAULTS[fault]
        body = run.change(body, old, new)
    return run.change(source, STOCK, body)


def contract(work):
    # Grant access only in the disposable direct-test build. Neither timed
    # library contains the extra assembly attribute.
    shutil.copy(run.ROOT / "global.json", work)
    lib = work / "src/csharp"
    shutil.copytree(run.ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    (lib / "Http11/Friend.cs").write_text(
        '[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("Probe")]\n')
    probe = work / "probe"
    probe.mkdir()
    shutil.copy(HERE.parent / "pool-observation/Probe.csproj", probe)
    shutil.copy(HERE / "Contract.cs.in", probe / "Program.cs")
    output = run.build(probe)
    source = (lib / FILE).read_text()
    for variant in ("stock", "candidate", *FAULTS):
        if variant != "stock":
            (lib / FILE).write_text(candidate(source, variant if variant in FAULTS else None))
            folder = run.build(lib / "Http11")
            shutil.copy(folder / "Http11.dll", output)
        result = subprocess.run(["dotnet", "Probe.dll"], cwd=output, capture_output=True,
                                timeout=45, text=True)
        if variant in FAULTS:
            if not result.returncode or f"InvalidDataException: {FAULTS[variant][2]}" not in result.stderr:
                raise ValueError(f"unexpected {variant} result: {result.stdout} {result.stderr}")
            print("Rejected", variant, flush=True)
        elif result.returncode or "ResponseDeadline contract passed" not in result.stdout:
            raise ValueError(f"unexpected {variant} result: {result.stdout} {result.stderr}")
        else:
            print(variant, "contract passed", flush=True)


def prepare(work):
    return run.prepare(work, checks=HERE / "Check.cs.in", check_type="CompletionChecks",
                       filename=FILE, transform=candidate)


def public_controls(work, apps):
    for app in apps.values():
        run.invoke(app, "check")
    # Direct MoveNext lets a synchronous transport
    # change the next write's ambient value within the same response.
    lib = work / "src/csharp"
    original = (run.ROOT / "src/csharp" / FILE).read_text()
    (lib / FILE).write_text(candidate(original, "context"))
    changed = run.build(lib / "Http11")
    shutil.copy(changed / "Http11.dll", apps["span"])
    result = subprocess.run(["dotnet", run.DRIVER, "check"], cwd=apps["span"], timeout=45,
                            capture_output=True, text=True)
    expected = "write 3 (separate body) inherited AsyncLocal 'write 2 (head or combined response)'"
    if not result.returncode or expected not in result.stderr:
        raise ValueError(f"unexpected context result: {result.stdout} {result.stderr}")
    print("Rejected context change between head and body", flush=True)


def report(folder):
    paired.replay(folder)
    print("Loopback medians | lanes | bytes | arm | GET/s | peak MiB | p50 us | p99 us")
    for name in ("aa", "ab"):
        with (folder / f"{name}.csv").open(newline="") as stream:
            groups = {}
            for row in csv.DictReader(stream):
                key = int(row["lanes"]), int(row["body_bytes"]), row["server"]
                groups.setdefault(key, []).append((int(row["requests"]) * 1e9 / int(row["wall_ns"]),
                                                   int(row["peak_kib"]) / 1024,
                                                   int(row["p50_ns"]) / 1000, int(row["p99_ns"]) / 1000))
        for key, rows in groups.items():
            rate, peak, p50, p99 = map(median, zip(*rows))
            print(name, *key, f"{rate:.0f} {peak:.2f} {p50:.1f} {p99:.1f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.report:
        return report(args.report)
    if args.capture and args.capture.resolve().is_relative_to(run.ROOT):
        parser.error("capture outside the repository")
    with tempfile.TemporaryDirectory() as tmp:
        contract(Path(tmp))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        apps = prepare(work)
        if args.check:
            return public_controls(work, apps)
        out = args.capture.resolve()
        run.measure(apps, out, paired.CASES)
        paired.sockets(work, apps, out)
        report(out)


if __name__ == "__main__":
    main()
