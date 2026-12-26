"""Check the shared C# request body budget and reject seven altered builds."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APPLICATION, BUDGET = "src/csharp/ServerApplication.cs", "src/csharp/RequestBodyBudget.cs"
DISPATCH = "src/csharp/Application.cs"


def forget(call):
    # Handler and AfterHints each publish a Task before waiting on it.
    # Anchor at the operation, and never search into a later callback.
    source = (ROOT / DISPATCH).read_text()
    start = "var operation = " + call + ";"
    if source.count(start) != 1:
        raise RuntimeError(f"ambiguous operation: {call}")
    block = source.split(start)[1].split("var operation = ", 1)[0]
    wait = "response = await task.WaitAsync(token);"
    assignment = "PendingApplication = task;"
    if block.count(wait) != 1 or block.split(wait)[0].count(assignment) != 1:
        raise RuntimeError(f"missing or ambiguous task publication: {call}")
    old = start + block.split(wait)[0] + wait
    return DISPATCH, old, old.replace(assignment, "PendingApplication = Task.CompletedTask;")


CHANGES = {
    "one budget per server": (APPLICATION, "options.BodyBudget ?? new(options.MaxBufferedBodyBytes)",
                              "new(options.BodyBudget?.Capacity ?? options.MaxBufferedBodyBytes)",
                              "listeners, chunks need three: HTTP/1.1 100, expected HTTP/1.1 503"),
    "never return a charge": (BUDGET, "Interlocked.Add(ref _available, bytes);",
                              "Interlocked.Add(ref _available, 0);", "listeners after completion: 0 of 4 bytes free"),
    "return a charge twice": (BUDGET, "Interlocked.Add(ref _available, bytes);",
                              "Interlocked.Add(ref _available, bytes * 2);",
                              "More bytes free than the budget holds"),
    "forget a running handler": (*forget("buffered.Handler(request!, token)"),
                                 "kept by a handler: 4 bytes free, expected 1"),
    "forget an Early Hints continuation": (*forget("response.AfterHints(token)"),
                                           "Retained body released early"),
    "forget a running producer": ("src/csharp/HttpResponseBody.cs", "wire.PendingApplication = task;",
                                  "wire.PendingApplication = Task.CompletedTask;",
                                  "kept by a producer: 4 bytes free, expected 1"),
    "decide on an old balance": (BUDGET, "long observed = Interlocked.CompareExchange(ref _available, free - bytes, free);",
                                 "Thread.Sleep(1); Interlocked.Add(ref _available, -bytes); long observed = free;", "load: held "),
}


def build_library(work):
    build = subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "--disable-build-servers",
                            "--verbosity", "quiet"], cwd=work, timeout=180, capture_output=True, text=True)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)


def run(work, mode):
    return subprocess.run(["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll", mode],
                          cwd=work, capture_output=True, text=True, timeout=60)


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copy(ROOT / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("bin", "obj"))
    build_library(work)
    for mode in ("body-budget", "early-hints"):
        result = run(work, mode)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        print(result.stdout.strip())
    for name, (file, old, new, failure) in CHANGES.items():
        source = (work / file).read_text()
        if source.count(old) != 1:
            raise RuntimeError(f"cannot apply: {name}")
        (work / file).write_text(source.replace(old, new))
        build_library(work)
        result = run(work, "body-budget")
        if name == "forget an Early Hints continuation":
            # Show what the original budget suite misses before checking
            # that the dedicated continuation test reports the right error.
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            print("body-budget alone missed the altered continuation")
            result = run(work, "early-hints")
        (work / file).write_text(source)
        # Require the failure this change should cause, not any crash.
        if result.returncode == 0 or "InvalidDataException: " + failure not in result.stderr:
            raise RuntimeError(f"not caught: {name}\n{result.stdout}{result.stderr}")
        if name == "decide on an old balance":
            # A load failure can also mean no refusals or no completions.
            # Only an observed overrun witnesses the stale debit here.
            found = re.search(r"InvalidDataException: load: held (\d+) of 7,", result.stderr)
            if not found or int(found[1]) <= 7:
                raise RuntimeError(f"no observed overrun: {result.stderr}")
            print("peak held:", found[1], "of 7")
        print("caught:", name, flush=True)
