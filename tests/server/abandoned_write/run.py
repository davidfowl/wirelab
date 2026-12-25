"""Check failure ordering on the current library and four private controls."""
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.server.admission.probe import ROOT, instrument

GUARD = '''        if (pending != null)
            throw new ApplicationFailure("Response producer abandoned a write");
'''
DRIVER = '''using Http11;
foreach (var cause in new[] { ExchangeOutcome.TransportFailed, ExchangeOutcome.ResponseTimeout, ExchangeOutcome.Cancelled })
foreach (string mode in new[] { "await", "abandon", "before", "caught", "throw", "cancelled" })
{
    if (cause == ExchangeOutcome.TransportFailed && mode is "before" or "throw" or "cancelled") continue;
    if (mode == "caught" && cause != ExchangeOutcome.TransportFailed) continue;
    try
    {
        bool self = mode is "throw" or "cancelled";
        await MetricsChecks.BlockedWrite(cause, self || mode is "abandon" or "before",
            mode == "before", mode == "caught", self, mode == "cancelled");
        Console.WriteLine($"{cause} {mode} ok");
    }
    catch (InvalidDataException e) { Console.WriteLine($"{cause} {mode} {e.Message}"); }
}
'''


def check(variant):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(ROOT / "global.json", work)
        for folder in ("src/csharp", "tests/library/csharp"):
            shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))
        app = work / "tests/library/csharp"
        (app / "Program.cs").write_text(DRIVER)
        source = work / "src/csharp/HttpResponseBody.cs"
        if variant == "early":
            instrument(source, [("producerCancelled = true;", "wire.Settle(ExchangeOutcome.ApplicationFailed);")])
        elif variant == "late":
            text = source.read_text()
            start = text.index("        catch (OperationCanceledException error) when (input == null")
            end = text.index("        catch (Exception error)", start)
            instrument(source, [(text[start:end], "")])
        elif variant == "previous":
            instrument(source, [(GUARD, "")])
        elif variant == "all":
            instrument(source, [(GUARD, GUARD.replace("pending != null", "failed"))])
        build = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                               cwd=app, text=True, capture_output=True, timeout=180)
        if build.returncode:
            raise ValueError(build.stdout + build.stderr)
        result = subprocess.check_output(["dotnet", app / "bin/Release/net11.0/Checks.dll"], text=True, timeout=30)
    lines = result.splitlines()
    expected = {"previous": 3, "all": 1, "late": 4, "early": 4, "current": 0}[variant]
    failures = [line for line in lines if not line.endswith(" ok")]
    if len(lines) != 13 or len(failures) != expected:
        raise ValueError(result)
    if variant == "previous":
        for cause, line in zip(("TransportFailed", "ResponseTimeout", "Cancelled"), failures, strict=True):
            if not line.startswith(cause + " abandon ") or not line.endswith("All: " + cause + "=1"):
                raise ValueError(result)
    if variant == "late":
        late = [(cause, mode) for cause in ("ResponseTimeout", "Cancelled") for mode in ("throw", "cancelled")]
        for (cause, mode), line in zip(late, failures, strict=True):
            if not line.startswith(f"{cause} {mode} ") or not line.endswith("All: " + cause + "=1"):
                raise ValueError(result)
    if variant == "early" and any(not line.endswith("counted ApplicationFailed before write release")
                                  for line in failures):
        raise ValueError(result)
    if variant == "all" and not (failures[0].startswith("TransportFailed caught ") and
                                 failures[0].endswith("All: ApplicationFailed=1")):
        raise ValueError(result)
    print(variant, len(lines), "schedules,", len(failures), "expected disagreements", flush=True)


if __name__ == "__main__":
    for name in ("current", "previous", "all", "late", "early"):
        check(name)
