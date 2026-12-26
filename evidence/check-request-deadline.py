"""Check the C# request completion sites in the same assemblies the schedules run."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.body import AWAIT, TASK, VALUE_TASK

INSPECT = ROOT / "verification/inspect/bin/Release/net11.0/Inspect.dll"
CHECKS = Path("tests/library/csharp/bin/Release/net11.0/Checks.dll")
FIELD = "Wire::System.Threading.CancellationToken <token>P"
THROW = "System.Threading.CancellationToken::Void ThrowIfCancellationRequested()"


CLOCK = "Wire::Void CheckBodyClock()"


def pre_wait(rows, raw, pc, payload):
    # Resolve receiver, fields and branch destinations here. Lean interprets
    # the extracted constant and both relative branches, including equality.
    for offset, symbol in ((0, "Wire::Mode payloadMode"), (9, "Wire::Int32 pos"),
                           (15, "Wire::Int32 end"), (23, CLOCK)):
        op = "call" if symbol == CLOCK else "ldfld"
        if (rows[pc + offset]["name"] != "ldarg.0" or rows[pc + offset + 1]["name"] != op
                or rows[pc + offset + 1]["symbol"] != symbol):
            raise ValueError("Unexpected pre-wait operand " + symbol)
    if (rows[pc + 7]["targets"] != [pc + 23] or rows[pc + 21]["targets"] != [pc + 29]
            or rows[pc + 29]["name"] != "ldarg.0" or payload != pc + 30):
        raise ValueError("Unexpected branch to clock or payload")
    return dict(branches=list(raw[pc+6:pc+9] + raw[pc+21:pc+23]),
                clockMethod=list(raw[pc+25:pc+29]))


def extract(dll, pull):
    args = ["ReadRequestAsync"] if pull else []  # Default inspector target is Wire.Session.
    data = json.loads(subprocess.check_output(["dotnet", INSPECT, *args, dll]))
    raw = bytes.fromhex(data["bytes"])
    rows = {r["start"]: r for r in data["rows"]}

    # Bind the metadata operands independently at the existing pre-read or
    # post-Continue check. No method offsets are shared between the two builds.
    name = " PayloadAvailable(" if pull else " Pump("
    [start] = [pc for pc, r in rows.items() if name in (r["symbol"] or "")]
    checks = sorted(pc for pc, r in rows.items() if pc < start and r["symbol"] == THROW)
    if pull:
        [call] = checks
    else:
        # 100 Continue now awaits both Write and FlushAsync before Pump.
        # Bind the same token at both samples and at the intervening flush.
        before, call = checks
        [flush] = [pc for pc, r in rows.items() if before < pc < call and
                   r["symbol"] == "System.IO.Stream::System.Threading.Tasks.Task FlushAsync(System.Threading.CancellationToken)"]
        if (rows[before - 5]["symbol"] != FIELD or rows[flush - 5]["symbol"] != FIELD or
                raw[before - 4:before] != raw[call - 4:call] or raw[flush - 4:flush] != raw[call - 4:call]):
            raise ValueError("Unexpected Continue cancellation token")
    if rows[call - 5]["symbol"] != FIELD:
        raise ValueError("Unexpected cancellation receiver")
    field = list(raw[call - 4:call])
    method = list(raw[call + 1:call + 5])

    # Follow the normal return only. Pump leaves the protected EOF region.
    task = f"({VALUE_TASK}`1[System.Int32])" if pull else f"({TASK}`1[Http11.HttpField[]])"
    wait = rows[rows[start]["end"]]
    if not (wait["symbol"] or "").startswith(AWAIT) or not wait["symbol"].endswith(task):
        raise ValueError("Expected an awaited read")
    end = wait["end"]
    if rows[end]["name"].split(".")[0] != "stloc" or rows[end]["slot"] != (
            "System.Int32 count" if pull else "Http11.HttpField[] trailers"):
        raise ValueError("Expected a saved read result")
    pc = rows[end]["end"]
    if not pull:
        if rows[pc]["name"] not in ("leave", "leave.s"):
            raise ValueError("Unexpected exit from Pump")
        [pc] = rows[pc]["targets"]
    # The guard, if present, precedes the count test or body-mode selection.
    limit = pc + 11 if rows[pc + 1]["name"] == "ldflda" else pc
    extra = {}
    if pull:
        extra = pre_wait(rows, raw, rows[call]["end"], start)
        # Also extract the empty slice of the deliberately unguarded build.
        after = limit if rows[limit]["slot"] == "System.Int32 count" else limit + 6
        if rows[after]["slot"] != "System.Int32 count":
            raise ValueError("Expected the count test")
        extra["postClock"] = list(raw[limit:after])
    elif (rows[limit]["name"] != "ldarg.0" or rows[limit + 1]["name"] != "call" or
          rows[limit + 1]["symbol"] != CLOCK or rows[limit + 6]["slot"] != "BodyHandling handling"):
        raise ValueError("Expected a clock sample before the buffered dispatch")
    return list(raw[pc:limit]), field, method, extra


def extract_guards(work, dll):
    buffered, field, method, _ = extract(dll, False)
    pull, other_field, other_method, extra = extract(dll, True)
    if (field, method) != (other_field, other_method):
        raise ValueError("Inconsistent token operands")
    print("Http11.dll", hashlib.sha256(dll.read_bytes()).hexdigest())
    comparison = subprocess.check_output(["dotnet", INSPECT, "body-budget", dll], text=True)
    values = dict(buffered=buffered, pull=pull, tokenField=field, throwMethod=method,
                  comparison=list(bytes.fromhex(comparison)), **extra)
    (work / "CompletionBytes.lean").write_text("namespace CompletionBytes\n" + "".join(
        f"def {key} : List Nat := {value}\n" for key, value in values.items()) + "end CompletionBytes\n")
    subprocess.run(["lean", "-o", "CompletionBytes.olean", "CompletionBytes.lean"], cwd=work, check=True)
    return values


def prove(work, dll, removed):
    values = extract_guards(work, dll)
    proof = subprocess.run(["lean", "ReadCompletion.lean"], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                           capture_output=True, text=True, timeout=60)
    failed = [name for name in ("buffered", "pull") if any(
        f"'ReadCompletion.{name}Guard'" in line and "sorryAx" in line for line in proof.stdout.splitlines())]
    if removed is None:
        if proof.returncode or "sorryAx" in proof.stdout or "'ReadCompletion.exactPrefix'" not in proof.stdout:
            raise RuntimeError(proof.stdout + proof.stderr)
        print(proof.stdout.strip())
    elif removed in ("empty", "publish"):
        name = "skipOnlyBuffered" if removed == "empty" else "publication"
        altered = values["branches"] == [0x17, 0x33, 14, 0x31, 6] if removed == "empty" else not values["postClock"]
        if (not altered or failed or proof.returncode != 1 or
                not any(f"'ReadCompletion.{name}'" in line and "sorryAx" in line
                        for line in proof.stdout.splitlines())):
            raise RuntimeError(proof.stdout + proof.stderr)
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
    for old, new in (("clock.GetTimestamp()", now),
                     ("clock.GetElapsedTime(bodyStart).Ticks", f"({now} - bodyStart)"),
                     ("timeout.CancelAfter(BodyLimit);", "timeout.CancelAfter(Timeout.Infinite);")):
        if original.count(old) != 1:
            raise ValueError("Missing clock site " + old)
        original = original.replace(old, new)

    clock_entry = entry.read_text()
    publication = "CheckBodyClock();\n            if (count == 0) return 0;"
    if original.count(publication) != 1 or original.count("pos >= end) CheckBodyClock();") != 1:
        raise ValueError("Expected the two pull clock sites")
    for variant, source in (
        ("original", original),
        ("strict", original.replace("=> elapsed < limit;", "=> elapsed <= limit;")),
        ("ignore", original.replace(f"({now} - bodyStart)", "0L")),
        ("entry", original),
        ("empty", original.replace("pos >= end) CheckBodyClock();", "pos > end) CheckBodyClock();")),
        ("publish", original.replace(publication, "if (count == 0) return 0;")),
    ):
        at_entry = variant in ("entry", "empty", "publish")
        entry.write_text(clock_entry.replace("CheckClock();", "CheckEntry();") if at_entry else clock_entry)
        (work / "src/csharp/Server.cs").write_text(source)
        subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "-v:q",
                        "--disable-build-servers"], cwd=work, check=True, timeout=180)
        if variant in ("strict", "empty", "publish"):
            prove(work, (work / CHECKS).with_name("Http11.dll"), variant)
        result = subprocess.run(["dotnet", CHECKS, "request-deadline"], cwd=work, text=True,
                                capture_output=True, timeout=45)
        if variant in ("original", "entry"):
            passed = "18 pull entry schedules passed" if at_entry else "45 request clock schedules passed"
            if result.returncode or passed not in result.stdout:
                raise RuntimeError(result.stdout + result.stderr)
            print(result.stdout.strip())
            continue
        offsets = [0] if variant == "strict" else [0, 1]
        if at_entry:
            ready = variant == "publish"
            message = "Published expired buffered bytes" if ready else "Started expired transport read"
            expected = [f"ready={ready} budget={budget} offset={offset} {message}"
                        for budget in ("Body", "Handler", "Tie") for offset in offsets]
        else:
            expected = [f"{cut} pull={pull} budget={budget} offset={offset} Connection ignored cancellation"
                        for cut in ("fixed", "chunk", "trailers")
                        for pull, budget in ((False, "Body"), (False, "Handler"), (True, "Body"),
                                             (True, "Handler"), (True, "Tie"))
                        for offset in offsets]
        if result.returncode != 1 or result.stderr.splitlines() != expected:
            raise RuntimeError(result.stdout + result.stderr)
        print(f"{variant} control failed exactly {len(expected)} schedules at offsets {offsets}.")


def main(work):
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


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        main(Path(folder))
