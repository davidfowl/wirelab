"""Check the C# request completion sites in the same assemblies the schedules run."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
CHECKS = Path("tests/library/csharp/bin/Release/net11.0/Checks.dll")
FIELD = "Wire::System.Threading.CancellationToken <token>P"
THROW = "System.Threading.CancellationToken::Void ThrowIfCancellationRequested()"


def extract(dll, pull):
    args = ["ReadRequestAsync"] if pull else []  # Default inspector target is Wire.Session.
    data = json.loads(subprocess.check_output(["dotnet", INSPECT, *args, dll]))
    raw = bytes.fromhex(data["bytes"])
    rows = {r["start"]: r for r in data["rows"]}
    if (data["locals"][1] != "Wire" or not rows[8]["symbol"].endswith("::Wire <>4__this")
            or rows[13]["name"] != "stloc.1"):
        raise ValueError("Expected the state machine receiver in local 1")

    # Bind the metadata operands independently at the existing pre-read or
    # post-Continue check. No method offsets are shared between the two builds.
    name = " PayloadAvailable(" if pull else " Pump("
    [start] = [pc for pc, r in rows.items() if name in (r["symbol"] or "")]
    [call] = [pc for pc, r in rows.items() if pc < start and r["symbol"] == THROW]
    if rows[call - 5]["symbol"] != FIELD:
        raise ValueError("Unexpected cancellation receiver")
    field = list(raw[call - 4:call])
    method = list(raw[call + 1:call + 5])

    # Follow the normal return only. Pump leaves the protected EOF region.
    result = "::Int32 GetResult()" if pull else "::Trailer[] GetResult()"
    [end] = [r["end"] for pc, r in rows.items() if pc > start and (r["symbol"] or "").endswith(result)]
    if rows[end]["name"] != ("stloc.3" if pull else "stloc.s"):
        raise ValueError("Expected a saved read result")
    pc = rows[end]["end"]
    if not pull:
        if rows[pc]["name"] not in ("leave", "leave.s"):
            raise ValueError("Unexpected exit from Pump")
        [pc] = rows[pc]["targets"]
    # The guard, if present, precedes the count test or body-mode selection.
    limit = pc + 11 if rows[pc + 1]["name"] == "ldflda" else pc
    if (rows[limit]["name"] != "ldloc.1" or rows[limit + 1]["name"] != "call" or
            rows[limit + 1]["symbol"] != "Wire::Void CheckBodyClock()" or
            rows[limit + 6]["name"] != ("ldloc.3" if pull else "ldarg.0")):
        raise ValueError("Expected a clock sample before the read result is used")
    return list(raw[pc:limit]), field, method


def prove(work, dll, removed):
    buffered, field, method = extract(dll, False)
    pull, other_field, other_method = extract(dll, True)
    if (field, method) != (other_field, other_method):
        raise ValueError("Inconsistent token operands")
    print("Http11.dll", hashlib.sha256(dll.read_bytes()).hexdigest())
    comparison = subprocess.check_output(["dotnet", INSPECT, "body-budget", dll], text=True)
    values = dict(buffered=buffered, pull=pull, tokenField=field, throwMethod=method,
                  comparison=list(bytes.fromhex(comparison)))
    (work / "CompletionBytes.lean").write_text("namespace CompletionBytes\n" + "".join(
        f"def {key} : List Nat := {value}\n" for key, value in values.items()) + "end CompletionBytes\n")
    subprocess.run(["lean", "-o", "CompletionBytes.olean", "CompletionBytes.lean"], cwd=work, check=True)
    proof = subprocess.run(["lean", "ReadCompletion.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                           capture_output=True, text=True, timeout=60)
    failed = [name for name in ("buffered", "pull") if any(
        f"'ReadCompletion.{name}Guard'" in line and "sorryAx" in line for line in proof.stdout.splitlines())]
    if removed is None:
        if proof.returncode or "sorryAx" in proof.stdout or "'ReadCompletion.exactPrefix'" not in proof.stdout:
            raise RuntimeError(proof.stdout + proof.stderr)
        print(proof.stdout.strip())
    elif removed == "strict":
        inclusive = [2, 3, 0xfe, 2, 0x16, 0xfe, 1, 0x2a]
        if (values["comparison"] != inclusive or failed or proof.returncode != 1 or
                not any("'ReadCompletion.deadline'" in line and "sorryAx" in line
                        for line in proof.stdout.splitlines())):
            raise RuntimeError(proof.stdout + proof.stderr)
    elif proof.returncode != 1 or failed != [removed] or values[removed]:
        raise RuntimeError(proof.stdout + proof.stderr)


def check(work, removed=None):
    build = ROOT if removed is None else work
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "-v:q",
                    "--disable-build-servers"], cwd=build, check=True, timeout=180)
    prove(work, (build / CHECKS).with_name("Http11.dll"), removed)
    run = subprocess.run(["dotnet", CHECKS, "request-deadline"], cwd=build,
                         capture_output=True, text=True, timeout=45)
    if removed is None:
        if run.returncode or "12 request read" not in run.stdout:
            raise RuntimeError(run.stdout + run.stderr)
        print(run.stdout.strip())
        return
    pull = removed == "pull"
    expected = []
    for cut in ("fixed", "chunk", "trailers"):
        message = "Unexpected handler dispatch"
        if pull:
            message = "Published late trailer completion" if cut == "trailers" else "Published late body bytes"
        expected.append(f"{cut} pull={pull} cancel=True {message}")
    if run.returncode != 1 or run.stderr.splitlines() != expected:
        raise RuntimeError(run.stdout + run.stderr)
    print(f"Removing the {removed} guard failed its Lean check and exactly three cancelled schedules.")


def clock_cases(work, original):
    # Substitute only time and wakeup delivery. Keep the production limit,
    # phase selection, clock comparison and publication sites in the test.
    entry = work / "tests/library/csharp/Program.cs"
    entry.write_text(entry.read_text().replace("RequestDeadlineChecks.Check();",
                                               "RequestDeadlineChecks.CheckClock();"))
    now = '(long)AppContext.GetData("Http11.RequestClock")!'
    for old, new in (("Stopwatch.GetTimestamp()", now),
                     ("Stopwatch.GetElapsedTime(bodyStart).Ticks", f"({now} - bodyStart)"),
                     ("timeout.CancelAfter(BodyLimit);", "timeout.CancelAfter(Timeout.Infinite);")):
        if original.count(old) != 1:
            raise ValueError("Missing clock site " + old)
        original = original.replace(old, new)

    for variant, source in (
        ("original", original),
        ("strict", original.replace("=> elapsed < limit;", "=> elapsed <= limit;")),
        ("ignore", original.replace(f"({now} - bodyStart)", "0L")),
    ):
        (work / "src/csharp/Server.cs").write_text(source)
        subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "-v:q",
                        "--disable-build-servers"], cwd=work, check=True, timeout=180)
        if variant == "strict":
            prove(work, (work / CHECKS).with_name("Http11.dll"), "strict")
        result = subprocess.run(["dotnet", CHECKS, "request-deadline"], cwd=work, text=True,
                                capture_output=True, timeout=45)
        if variant == "original":
            if result.returncode or "45 request clock schedules passed" not in result.stdout:
                raise RuntimeError(result.stdout + result.stderr)
            print(result.stdout.strip())
            continue
        offsets = [0] if variant == "strict" else [0, 1]
        expected = [f"{cut} pull={pull} budget={budget} offset={offset} Connection ignored cancellation"
                    for cut in ("fixed", "chunk", "trailers")
                    for pull, budget in ((False, "Body"), (False, "Handler"), (True, "Body"),
                                         (True, "Handler"), (True, "Tie"))
                    for offset in offsets]
        if result.returncode != 1 or result.stderr.splitlines() != expected:
            raise RuntimeError(result.stdout + result.stderr)
        print(f"{variant} control failed exactly {len(expected)} schedules at offsets {offsets}.")


with tempfile.TemporaryDirectory() as folder:
    work = Path(folder)
    shutil.copy(ROOT / "global.json", work)
    shutil.copy(ROOT / "lean/ReadCompletion.lean", work)
    for path in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / path, work / path, ignore=shutil.ignore_patterns("obj", "bin"))
    source = work / "src/csharp/Server.cs"
    original = source.read_text()
    check(work)
    for name, anchor in (("buffered", "CheckBodyClock();\n                if (handling != BodyHandling.Pull)"),
                         ("pull", "CheckBodyClock();\n            if (count == 0) return 0;")):
        indent = " " * (16 if name == "buffered" else 12)
        site = "token.ThrowIfCancellationRequested();\n" + indent + anchor
        if original.count(site) != 1:
            raise ValueError(f"Expected one {name} guard")
        source.write_text(original.replace(site, anchor))
        check(work, name)
    clock_cases(work, original)
