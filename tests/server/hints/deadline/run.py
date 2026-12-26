"""Replay the deadline boundary from a TLC counterexample on the .NET writer."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from bench.csharp.held_chunks.run import ROOT, change
from tests.server.admission.blood_recheck.model import JAR, PIN
from .rattle import RESET, reset

HERE = Path(__file__).resolve().parent


def model(renew, buffered=False, fair=True):
    config = (HERE / "Deadline.cfg").read_text()
    if config.count("Reset = FALSE") != 1:
        raise ValueError("expected one clock policy")
    if buffered:
        config = config.replace("Buffered = FALSE", "Buffered = TRUE")
    if renew:
        config = config.replace("Reset = FALSE", "Reset = TRUE")
    with tempfile.TemporaryDirectory() as folder:
        text = (HERE / "Deadline.tla").read_text()
        if not fair:
            text = text.replace(r" /\ WF_vars(Work)", "")
        Path(folder, "Deadline.tla").write_text(text)
        Path(folder, "Deadline.cfg").write_text(config)
        result = subprocess.run(
            ["java", "-Xmx512m", "-XX:+UseParallelGC", "-cp", str(JAR),
             "tlc2.TLC", "-workers", "1", "-fp", "0", "Deadline"],
            cwd=folder, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    log = result.stdout
    if not fair:
        if not result.returncode or "Temporal properties were violated" not in log or "Stuttering" not in log:
            raise RuntimeError(log[-3000:])
        print("Without weak fairness, stuttering violates Progress.")
        return log
    expected = "Invariant NoLateWrite is violated" if renew else "No error has been found"
    if expected not in log or (result.returncode != 0) != renew:
        raise RuntimeError(log[-3000:])
    print(expected, [line for line in log.splitlines() if "distinct states found" in line][-1])
    return log


def boundary(log):
    states = re.split(r"^State \d+: <", log, flags=re.M)[1:]
    actions = [s.split()[0] for s in states]
    decision = states[-1]
    if actions != ["Initial", "Pipeline", "ForwardRequest", "ForwardRequest", "WriteHint",
                   "FlushHint", "Callback", "Generate", "WriteFinal"]:
        raise ValueError(actions)
    values = {name: int(value) for name, value in
              re.findall(r"\b(cost|origin|elapsed|forwarded) = (\d+)", decision)}
    if values != {"cost": 2, "elapsed": 3, "origin": 1, "forwarded": 2}:
        raise ValueError(decision)
    print(" -> ".join(actions), values)
    return values["cost"]


def replay(work, renew, costs):
    shutil.copy(ROOT / "global.json", work)
    library = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", library, ignore=shutil.ignore_patterns("bin", "obj"))
    if renew:
        anchor = "if (response.DuplexWriter != null) throw new InvalidDataException();"
        change(library / "Application.cs", anchor,
               "if (hintBudgetStarted) deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);\n"
               "            " + anchor)
    project = work / "bench/csharp"
    project.mkdir(parents=True)
    shutil.copy(ROOT / "bench/csharp/AllocationProbe.csproj", project)
    shutil.copy(ROOT / "tests/library/csharp/ManualClock.cs", project)
    shutil.copy(HERE / "Program.cs.in", project / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "--disable-build-servers"],
                   cwd=project, check=True, timeout=180)
    probe = project / "bin/Release/net11.0/AllocationProbe.dll"
    rows = subprocess.check_output(["dotnet", probe, *map(str, costs)],
                                   cwd=project, text=True, timeout=60).splitlines()
    expected = [f"{n} 103,200,200 2 completed" if n + (0 if renew else 1) < 3
                else f"{n} 103 1 timeout" for n in costs]
    if rows != expected:
        raise AssertionError((renew, expected, rows))
    print("reset" if renew else "shared", rows)


def main():
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC build")
    source = (ROOT / "src/rattle/src/lib.rs").read_bytes().decode()
    original = reset(source)
    altered = reset(source.replace(*RESET))
    if (original, altered) != (False, True):
        raise ValueError("expected a shared clock and a reset control")
    bypass = source.replace("let output = self.output(reader.get_mut(), hinted);",
                            "let output = self.output(reader.get_mut(), None);")
    try:
        reset(bypass)
    except ValueError as error:
        if "unrecognized Rattle deadline change" not in str(error):
            raise
    else:
        raise AssertionError("Rattle handoff bypass accepted")
    model(original)
    model(original, fair=False)
    # Match the in-memory transport: both requests are available before
    # the first hint. Check both policies under that same restriction.
    model(original, buffered=True)
    cost = boundary(model(altered, buffered=True))
    for renew in (original, altered):
        with tempfile.TemporaryDirectory() as folder:
            replay(Path(folder), renew, (cost - 1, cost, cost + 1))


if __name__ == "__main__":
    main()
