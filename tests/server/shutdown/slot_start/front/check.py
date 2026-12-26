"""Check private startup gates against #233's existing listener oracles."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..run import ROOT, build, instrument
from .variants import configure


def stop(work):
    for arm in ("wave", "wave-stopFirst", "wave-falseLast"):
        binary = build(work / arm, "Wave", arm)
        print("Wave", arm, flush=True)
        command = ["dotnet", binary, arm]
        if arm != "wave-falseLast":
            subprocess.run(command, check=True, timeout=180)
            continue
        result = subprocess.run(command, capture_output=True, text=True, timeout=180)
        if (result.returncode != 2 or len(result.stdout.splitlines()) != 2
                or result.stderr.strip() != "wrong group decision at slots=2 group=1"):
            raise RuntimeError("expected refusal at the last group of two slots")
        print("Caught", result.stderr.strip())


def launch(work, candidate="wave"):
    for name, arm in (("Start", candidate), ("Live", candidate), ("Join", candidate),
                      ("Join", candidate + "-skip")):
        with TemporaryDirectory(dir=work) as tmp:
            binary = build(Path(tmp) / arm, name, arm)
            args = ["Join"] if name == "Join" else []
            print(name, arm, flush=True)
            subprocess.run(["dotnet", binary, arm, *args], check=True, timeout=180)


def fanout(work, arms=("signal", "async")):
    for arm in arms:
        with TemporaryDirectory(dir=work) as tmp:
            binary = build(Path(tmp) / arm, "Fanout", arm)
            print("Fanout", arm, flush=True)
            result = subprocess.run(["dotnet", binary, arm], text=True, check=True,
                                    stdout=subprocess.PIPE, timeout=180)
            lines = result.stdout.splitlines()
            expected = [f"slots={n} graceful={graceful} mode={mode}"
                        for n in (1, 2, 3, 8, 128) for graceful in (False, True)
                        for mode in ("stop", "aggregate", "late", "falseLast", "skipLast")
                        if mode not in ("falseLast", "skipLast") or (arm == "signal" and n > 1)]
            if lines != expected:
                raise ValueError("incomplete release controls")
            print(result.stdout, end="", flush=True)


def listeners(work, candidate="wave"):
    # Copy the harness sources without the archived admission measurements.
    shutil.copy(ROOT / "global.json", work)
    for tree in ("src/csharp", "tests/server/simulation"):
        shutil.copytree(ROOT / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))
    for path in ("tests/__init__.py", "tests/server/admission/probe.py",
                 *(f"tests/library/csharp/{n}.cs" for n in ("ManualClock", "ScriptedStream", "ScheduleContext")),
                 *("tests/server/admission/startup/" + n for n in
                   ("run.py", "control.py", "Startup.lean", "Startup.csproj", "Program.cs"))):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, work / path)
    configure(work / "src/csharp", candidate, False)
    if candidate == "lift":
        # Preserve the accept trace in the private explicit-argument build.
        run = work / "tests/server/admission/startup/run.py"
        source = run.read_text()
        if source.count("await Serve(accepted);") != 2:
            raise ValueError("expected both sides of the accept trace")
        run.write_text(source.replace("await Serve(accepted);", "await Serve(accepted, index, slot);"))
    if candidate == "pool":
        instrument(work / "tests/server/admission/startup/control.py", [
            ('"new Task[settings.MaxConnections]", "new Task[settings.MaxConnections + 1]"',
             '"new ValueTask[settings.MaxConnections]", "new ValueTask[settings.MaxConnections + 1]"')
        ])
    if candidate == "first":
        instrument(work / "tests/server/admission/startup/run.py", [
            ('("ready.SetResult(true);", "SlotTrace.Publish(); ready.SetResult(true);")',
             '("first.SetResult(true);", "SlotTrace.Publish(); first.SetResult(true);")')
        ])
    if candidate in ("signal", "groups"):
        # Move the existing observation hook to the same point immediately
        # before the first decision. Check the same schedules and predicates.
        release = "Publish(true);" if candidate == "groups" else "idle.Publish(launched, true);"
        instrument(work / "tests/server/admission/startup/run.py", [
            ('("ready.SetResult(true);", "SlotTrace.Publish(); ready.SetResult(true);")',
             f'("{release}", "SlotTrace.Publish(); {release}")')
        ])
    for command in (["tests/server/simulation/listener.py"],
                    ["-m", "tests.server.admission.startup.run", "--live"],
                    ["-m", "tests.server.admission.startup.control"]):
        subprocess.run([sys.executable, "-B", *command], cwd=work, check=True, timeout=600)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--first", action="store_true", help="check inline first accept")
    mode.add_argument("--groups", action="store_true", help="check launcher-owned groups of eight")
    mode.add_argument("--lift", action="store_true", help="check explicit worker arguments")
    mode.add_argument("--signal", action="store_true", help="check the per-slot gate")
    mode.add_argument("--fanout", action="store_true", help="only check decisions during publication")
    mode.add_argument("--stop", action="store_true", help="only replay the stopFirst counterexample")
    args = cli.parse_args()
    with TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=2) as pool:
        if args.first:
            launch(Path(tmp), "first")
            listeners(Path(tmp), "first")
            sys.exit(0)
        if args.groups:
            jobs = [pool.submit(f, Path(tmp), "groups") for f in (launch, listeners)]
            for job in jobs:
                job.result()
            sys.exit(0)
        if args.lift:
            fanout(Path(tmp), ("lift",))
            launch(Path(tmp), "lift")
            listeners(Path(tmp), "lift")
            sys.exit(0)
        if args.fanout or args.signal:
            fanout(Path(tmp))
            if args.signal:
                launch(Path(tmp), "signal")
                listeners(Path(tmp), "signal")
            sys.exit(0)
        tasks = (stop,) if args.stop else (launch, listeners, stop)
        jobs = [pool.submit(f, Path(tmp)) for f in tasks]
        for job in jobs:
            job.result()
