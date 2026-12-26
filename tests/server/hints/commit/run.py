"""Replay the public .NET Early Hints writer under all four suspension bits."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from bench.csharp.held_chunks.run import ROOT, change

HERE = Path(__file__).resolve().parent
WRITE = "await deadline.WriteAsync(transport, output.Written);"
FLUSH = "await transport.FlushAsync(token);"
INDENT = " " * 24
PAIR = WRITE + "\n" + INDENT + FLUSH


def capture(work, replacement):
    shutil.copy(ROOT / "global.json", work)
    library = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", library, ignore=shutil.ignore_patterns("bin", "obj"))
    if replacement:
        change(library / "Application.cs", PAIR, replacement)
    project = work / "bench/csharp"
    project.mkdir(parents=True)
    shutil.copy(ROOT / "bench/csharp/AllocationProbe.csproj", project)
    shutil.copy(HERE / "Program.cs.in", project / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "--disable-build-servers"],
                   cwd=project, check=True, timeout=180)
    probe = project / "bin/Release/net11.0/AllocationProbe.dll"
    rows = subprocess.check_output(["dotnet", probe], cwd=project, text=True, timeout=60)
    if [line.partition(" ")[0] for line in rows.splitlines()] != list(map(str, range(16))):
        raise ValueError(f"Expected one trace per suspension mask in order, got {rows!r}")
    return rows


def check(name, rows, expected):
    # A weaker contract sees invocation order but omits I/O completions.
    # Check that this actually misses the two deliberate changes.
    for row in rows.splitlines():
        starts = [event for event in row.split()[1:] if event not in {"W1", "W2", "F1", "F2"}]
        if starts != "w1 f1 c1 w2 f2 c2 end next done".split():
            raise AssertionError(f"{name}: invocation order changed in {row}")
    verdict = subprocess.run(["lean", "--run", HERE / "Commit.lean"], input=rows,
                             stdout=subprocess.PIPE, text=True, timeout=90)
    if (verdict.returncode != int(bool(expected)) or
            verdict.stdout.splitlines() != [f"reject {m}" for m in expected]):
        raise AssertionError(f"{name}: expected rejections {expected}, got "
                             f"{verdict.returncode} {verdict.stdout!r}\n{rows}")
    print(f"{name}: {len(rows.splitlines())} pass invocation order, Lean rejected {expected}")


def main():
    cases = [
        ("original", None, 0),
        ("flush before write completes",
         PAIR.replace("await deadline", "var pendingHint = deadline") + "\n" + INDENT +
         "await pendingHint;", 0b0101),
        ("ignore flush completion", PAIR.replace("await transport", "_ = transport"), 0b1010),
    ]
    # Both hints share a call site. Changing only the second iteration
    # distinguishes the two write bits and the two flush bits. Neither
    # GET has an Expect grant, and remaining has already been decremented.
    for name, replacement, bits in cases[1:]:
        second = ("if (remaining == options.MaxInterim - 2) {\n" + INDENT +
                  replacement + "\n" + INDENT + "} else {\n" + INDENT + PAIR +
                  "\n" + INDENT + "}")
        cases.append((name + " on hint 2 only", second, bits & 0b1100))
    for name, replacement, bits in cases:
        with tempfile.TemporaryDirectory() as folder:
            rows = capture(Path(folder), replacement)
        check(name, rows, [mask for mask in range(16) if mask & bits])


if __name__ == "__main__":
    main()
