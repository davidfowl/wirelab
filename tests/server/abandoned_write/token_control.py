"""Replay held writes from isolated Release builds against the Lean decision."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.server.admission.probe import ROOT, instrument

HERE = Path(__file__).resolve().parent
DRIVER = """using Http11;
foreach (var later in new[] { ExchangeOutcome.Cancelled, ExchangeOutcome.ResponseTimeout })
foreach (bool check in new[] { false, true })
foreach (int offset in new[] { -1, 0, 1 })
{
    if (check && offset < 0) continue;
    try
    {
        await MetricsChecks.BlockedWrite(later, true, elapsedOffset: offset, checkDeadline: check);
    }
    catch (InvalidDataException error) when (error.Message.Contains(". All: "))
    {
        // Keep the observed counter even if the existing assertion fired.
    }
}
"""


def capture(work, variant):
    shutil.copy(ROOT / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("bin", "obj"))
    project = work / "tests/library/csharp"
    (project / "Program.cs").write_text(DRIVER)
    # Capture the scripted clock before the late interruption and the sole
    # nonzero counter immediately before the independent C# assertion.
    instrument(project / "MetricsChecks.cs", [
        ("        clock.HoldTimers = false;", """        long sampled = clock.Elapsed.Ticks;
        clock.HoldTimers = false;"""),
        ("        Equal(name, metrics, elapsedOffset", """        var actual = Enum.GetValues<ExchangeOutcome>().Single(o => metrics[o] != 0);
        if (metrics[actual] != 1) throw new InvalidDataException("duplicate count");
        Console.WriteLine($"{cause} {checkDeadline} {sampled} {Short.Ticks} {actual}");
        Equal(name, metrics, elapsedOffset"""),
    ])
    source = work / "src/csharp/HttpResponseBody.cs"
    if variant == "previous":
        source.write_bytes(subprocess.check_output(
            ["git", "show", "6958d01:src/csharp/HttpResponseBody.cs"], cwd=ROOT))
    elif variant == "strict":
        instrument(source, [("&& deadline.Expired;", "&& deadline.PastLimit;"),
                            ("internal bool Expired =>", """internal bool PastLimit => clock.GetElapsedTime(start) > limit;
    internal bool Expired =>""")])
    elif variant == "token":
        instrument(source, [("&& deadline.Expired;", ";")])
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "--disable-build-servers"],
                   cwd=project, text=True, check=True, timeout=180)
    out = project / "bin/Release/net11.0"
    lines = subprocess.check_output(["dotnet", out / "Checks.dll"], text=True, timeout=60).splitlines()
    print(variant, hashlib.sha256((out / "Http11.dll").read_bytes()).hexdigest(), flush=True)
    return lines


def main():
    cases = [(later, check, offset) for later in ("Cancelled", "ResponseTimeout")
             for check in ("False", "True") for offset in (-1, 0, 1)
             if check == "False" or offset >= 0]
    proof = ["import Token"]
    for variant in ("current", "previous", "strict", "token"):
        with tempfile.TemporaryDirectory() as tmp:
            lines = capture(Path(tmp), variant)
        misses = 0
        for case, line in zip(cases, lines, strict=True):
            later, check, offset = case
            cause, internal, elapsed, limit, observed = line.split()
            if (cause, internal, int(elapsed), int(limit)) != (later, check, 1500000 + offset, 1500000):
                raise ValueError(line)
            expected = "ResponseTimeout" if offset >= 0 else "ApplicationFailed"
            if variant == "previous":
                expected = later
            elif variant == "strict" and offset == 0:
                expected = "ApplicationFailed"
            elif variant == "token":
                expected = "ResponseTimeout"
            if observed != expected:
                raise ValueError(f"{variant}: {line}, expected {expected}")
            wrong = (observed != ("ResponseTimeout" if offset >= 0 else "ApplicationFailed"))
            misses += wrong
            negate = "¬ " if wrong else ""
            proof.append(f"example : {negate}Token.Observed true {elapsed} {limit} .{observed} := by decide")
        print(variant, "disagreements", misses, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Token.lean", tmp)
        Path(tmp, "Rows.lean").write_text("\n".join(proof) + "\n")
        for name in ("Token", "Rows"):
            subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=tmp,
                           env=dict(os.environ, LEAN_PATH=tmp), check=True, timeout=120)


if __name__ == "__main__":
    main()
