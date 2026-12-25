"""Check the shared C# request body budget and reject six altered builds."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APPLICATION, BUDGET = "src/csharp/ServerApplication.cs", "src/csharp/RequestBodyBudget.cs"
CHANGES = {
    "one budget per server": (APPLICATION, "options.BodyBudget ?? new(options.MaxBufferedBodyBytes)",
                              "new(options.BodyBudget?.Capacity ?? options.MaxBufferedBodyBytes)",
                              "listeners, chunks need three: HTTP/1.1 100, expected HTTP/1.1 503"),
    "never return a charge": (APPLICATION, "== 0) budget.Return(bytes);",
                              "< 0) budget.Return(bytes);", "listeners after completion: 0 of 4 bytes free"),
    "return a charge twice": (APPLICATION, "== 0) budget.Return(bytes);",
                              "== 0) { budget.Return(bytes); budget.Return(bytes); }",
                              "More bytes free than the budget holds"),
    "forget a running handler": (APPLICATION, "wire.BodyCharge is { } charge ? Keep(charge) : handler",
                                 "wire.BodyCharge is { } charge && options is null ? Keep(charge) : handler",
                                 "kept by a handler: 4 bytes free, expected 1"),
    "forget a running producer": (APPLICATION, "if (response.Producer is { } produce)",
                                  "if (response.Producer is { } produce && !response.Body.IsEmpty)",
                                  "kept by a producer: 4 bytes free, expected 1"),
    "decide on an old balance": (BUDGET, "long observed = Interlocked.CompareExchange(ref _available, free - bytes, free);",
                                 "Thread.Sleep(1); Interlocked.Add(ref _available, -bytes); long observed = free;", "load: held "),
}


def run(work):
    build = subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "--disable-build-servers",
                            "--verbosity", "quiet"], cwd=work, timeout=180, capture_output=True, text=True)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    return subprocess.run(["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll", "body-budget"],
                          cwd=work, capture_output=True, text=True, timeout=60)


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copy(ROOT / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("bin", "obj"))
    result = run(work)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout.strip())
    for name, (file, old, new, failure) in CHANGES.items():
        source = (work / file).read_text()
        if source.count(old) != 1:
            raise RuntimeError(f"cannot apply: {name}")
        (work / file).write_text(source.replace(old, new))
        result = run(work)
        (work / file).write_text(source)
        # Require the failure this change should cause, not any crash.
        if result.returncode == 0 or "InvalidDataException: " + failure not in result.stderr:
            raise RuntimeError(f"not caught: {name}\n{result.stdout}{result.stderr}")
        print("caught:", name, flush=True)
