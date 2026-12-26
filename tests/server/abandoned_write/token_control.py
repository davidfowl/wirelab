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
foreach (string mode in new[] { "same", "foreign", "clock" })
foreach (int offset in new[] { -1, 0, 1 })
{
    if (mode == "clock" && offset < 0) continue;
    try
    {
        await MetricsChecks.BlockedWrite(later, true, elapsedOffset: offset,
            checkDeadline: mode == "clock", foreign: mode == "foreign");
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
        Console.WriteLine($"{cause} {checkDeadline} {original == null || original.CancellationToken == supplied} {sampled} {Short.Ticks} {actual}");
        Equal(name, metrics, elapsedOffset"""),
    ])
    source = work / "src/csharp/HttpResponseBody.cs"
    if variant == "previous":
        # Replay the old producer while keeping the current buffer API
        # and deadline accessor used by the rest of the library.
        previous = subprocess.check_output(
            ["git", "show", "7801a1e:src/csharp/HttpResponseBody.cs"], cwd=ROOT, text=True)
        marker = "    internal async ValueTask ProduceAsync("
        current = source.read_text()
        if previous.count(marker) != 1 or current.count(marker) != 1:
            raise ValueError("Expected a unique producer method")
        source.write_text(current[:current.index(marker)] + previous[previous.index(marker):])
    elif variant == "strict":
        instrument(source, [("&& deadline.Expired;", "&& deadline.PastLimit;"),
                            ("internal bool Expired =>", """internal bool PastLimit => clock.GetElapsedTime(start) > limit;
    internal bool Expired =>""")])
    elif variant == "token":
        instrument(source, [("&& deadline.Expired;", ";")])
    elif variant == "clock":
        instrument(source, [("error.CancellationToken == deadline.Token && deadline.Expired;", "deadline.Expired;"),
                            ("catch (OperationCanceledException error) when (input == null",
                             "catch (OperationCanceledException) when (input == null")])
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "--disable-build-servers"],
                   cwd=project, text=True, check=True, timeout=180)
    out = project / "bin/Release/net11.0"
    lines = subprocess.check_output(["dotnet", out / "Checks.dll"], text=True, timeout=60).splitlines()
    print(variant, hashlib.sha256((out / "Http11.dll").read_bytes()).hexdigest(), flush=True)
    return lines


def main():
    cases = [(later, mode, offset) for later in ("Cancelled", "ResponseTimeout")
             for mode in ("same", "foreign", "clock") for offset in (-1, 0, 1)
             if mode != "clock" or offset >= 0]
    proof = ["import Token"]
    for variant in ("current", "previous", "strict", "token", "clock"):
        with tempfile.TemporaryDirectory() as tmp:
            lines = capture(Path(tmp), variant)
        misses = 0
        for (later, mode, offset), line in zip(cases, lines, strict=True):
            cause, internal, match, elapsed, limit, observed = line.split()
            same = mode != "foreign"
            if (cause, internal, match, int(elapsed), int(limit)) != (
                    later, str(mode == "clock"), str(same), 1500000 + offset, 1500000):
                raise ValueError(line)
            decision = "ResponseTimeout" if same and offset >= 0 else "ApplicationFailed"
            expected = decision
            if variant == "previous" and same:
                expected = later
            elif variant == "strict" and offset == 0:
                expected = "ApplicationFailed"
            elif (variant == "token" and same) or (variant == "clock" and offset >= 0):
                expected = "ResponseTimeout"
            if observed != expected:
                raise ValueError(f"{variant}: {line}, expected {expected}")
            wrong = observed != decision
            misses += wrong
            negate = "¬ " if wrong else ""
            proof.append(f"example : {negate}Token.Observed {match.lower()} {elapsed} {limit} .{observed} := by decide")
        print(variant, "disagreements", misses, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Token.lean", tmp)
        Path(tmp, "Rows.lean").write_text("\n".join(proof) + "\n")
        for name in ("Token", "Rows"):
            subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=tmp,
                           env=dict(os.environ, LEAN_PATH=tmp), check=True, timeout=120)


if __name__ == "__main__":
    main()
