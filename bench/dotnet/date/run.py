"""Measure a same-second date formatting cache in a private C# build."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

from bench.dotnet.absolute import run
from bench.dotnet.header_capacity.single import run as paired

HERE = Path(__file__).resolve().parent
FORMAT = """            if (!Utf8Formatter.TryFormat(DateTime.UtcNow, Reserve(29), out int written, 'R') || written != 29)
                throw new InvalidDataException();
            Count += written;"""
COPY = """            CopyDate(DateTime.UtcNow, Reserve(29));
            Count += 29;"""


def candidate(source):
    start = "        public void Start(int status, bool close)"
    helper = (HERE / "Cache.cs.in").read_text()
    return run.change(run.change(source, FORMAT, COPY), start, helper + "\n" + start)


def prepare(work):
    # The common builder copies source files, so supply the repository's
    # application GC configuration before compiling either host.
    shutil.copy(run.ROOT / "Directory.Build.props", work)
    check = work / "Combined.cs"
    prefix = (HERE.parent / "status_prefix/Check.cs.in").read_text()
    check.write_text(prefix + "\n" + (HERE / "Check.cs.in").read_text())
    apps = run.prepare(work, checks=check, check_type="DateChecks",
                       filename="ResponseBuffer.cs", transform=candidate)
    run.invoke(apps["stock"], "check")
    run.invoke(apps["span"], "check", env=dict(os.environ, WIRELAB_DATE_CHECK="1"))
    return apps


def inspect(work, apps):
    # Require successful extraction from stock before attributing a
    # refusal to the candidate. Never treat a compiler crash as evidence.
    project = shutil.copytree(run.ROOT / "verification/error_writer", work / "reader",
                              ignore=shutil.ignore_patterns("bin", "obj"))
    reader = run.build(project) / "Reader.dll"
    for name, app in apps.items():
        result = subprocess.run(["dotnet", reader, app / "Http11.dll"], cwd=work,
                                capture_output=True, text=True, timeout=60)
        if name == "stock":
            if result.returncode or not result.stdout.rstrip().endswith("end WriterBytes"):
                raise ValueError("could not extract baseline writer")
        elif not result.returncode or "System.IO.InvalidDataException: Start" not in result.stderr:
            raise ValueError("review the compiled writer boundary again")
    print("Stock extracted, cached Start outside the current proof", flush=True)


def controls(work, apps):
    inspect(work, apps)
    # Change the cache independently of the wire checks. A syntactically
    # valid stale date can pass the 1,600 status-line checks.
    lib = work / "src/csharp"
    path = lib / "ResponseBuffer.cs"
    original = path.read_text()
    for old, new, phase in [("previousKey != key", "previousKey < key", "rollback"),
                            ("TimeSpan.TicksPerSecond + 1", "TimeSpan.TicksPerSecond", "empty")]:
        path.write_text(run.change(original, old, new))
        changed = run.build(lib / "Http11")
        probe = apps["span"]
        shutil.copy(changed / "Http11.dll", probe)
        result = subprocess.run(["dotnet", run.DRIVER, "check"], cwd=probe, timeout=60,
                                env=dict(os.environ, WIRELAB_DATE_CHECK="1"), text=True, capture_output=True)
        if (not result.returncode or "Verified 800 connections" not in result.stdout
                or f"Wrong Date at {phase}" not in result.stderr):
            raise ValueError(f"unexpected result for {phase}: {result.stderr[-500:]}")
        print("Rejected", phase, "control", flush=True)


def main(args):
    if not __debug__ or len(args) != 1:
        raise SystemExit("enable assertions and supply --check, --report or a new output directory")
    if args == ["--report"]:
        return paired.replay(HERE / "results")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory).resolve()
        apps = prepare(work)
        if args == ["--check"]:
            return controls(work, apps)
        out = Path(args[0]).resolve()
        run.measure(apps, out, paired.CASES)
        paired.sockets(work, apps, out)
        paired.replay(out)


if __name__ == "__main__":
    main(sys.argv[1:])
