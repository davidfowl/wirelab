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


STEPS = ("write", "flush", "callback")


def model(renew, delay="any", buffered=False, fair=True):
    config = (HERE / "Deadline.cfg").read_text()
    for key, value in (('Renew = "never"', f'Renew = "{renew}"'),
                       ('Delay = "any"', f'Delay = "{delay}"'),
                       ('Buffered = FALSE', f'Buffered = {str(buffered).upper()}')):
        if config.count(key) != 1:
            raise ValueError(f"expected one {key}")
        config = config.replace(key, value)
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
    late = renew != "never" and STEPS.index(delay) <= STEPS.index(renew)
    expected = "Invariant NoLateWrite is violated" if late else "No error has been found"
    if expected not in log or (result.returncode != 0) != late:
        raise RuntimeError(log[-3000:])
    stats = [line for line in log.splitlines() if "distinct states found" in line][-1]
    print(renew, delay, expected, stats)
    return boundary(log, delay, renew) if late else None


def boundary(log, delay, renew):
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
    for i, state in enumerate(states[4:7]):
        tick = int(i >= STEPS.index(delay))
        origin = int(i >= STEPS.index(renew))
        if (f'delay = "{delay}"' not in state or f"elapsed = {tick}" not in state or
                f"origin = {origin}" not in state):
            raise ValueError(state)
    print(" -> ".join(actions), values)
    return values["cost"]


def replay(work, mode, costs, violations):
    shutil.copy(ROOT / "global.json", work)
    library = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", library, ignore=shutil.ignore_patterns("bin", "obj"))
    if mode == "write":
        anchor = "await deadline.WriteAsync(transport, output.Written);"
        change(library / "Application.cs", anchor, anchor + "\n"
               "                        deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);")
    elif mode == "flush":
        anchor = "var operation = response.AfterHints(token);"
        change(library / "Application.cs", anchor,
               "deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);\n"
               "                    " + anchor)
    elif mode == "callback":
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
    expected = []
    for delay in reversed(STEPS):
        renewed = (mode, delay) in violations
        for n in costs:
            outcome = "103,200,200 2 completed" if n + (0 if renewed else 1) < 3 else "103 1 timeout"
            expected.append(f"{delay} {n} {outcome}")
    if rows != expected:
        raise AssertionError((mode, expected, rows))
    print(mode, rows)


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
    shared, restart = ("callback" if flag else "never" for flag in (original, altered))
    model(shared)
    model(shared, fair=False)
    model(shared, buffered=True)
    # Restrict each altered run to one delay location. Otherwise TLC
    # stops at the first violation and can hide the other two schedules.
    modes = (shared, restart, "flush", "write")
    violations = {}
    for mode in modes[1:]:
        for delay in STEPS:
            cost = model(mode, delay, buffered=True)
            if cost is not None:
                violations[mode, delay] = cost
    cost = violations[restart, restart]
    for mode in modes:
        with tempfile.TemporaryDirectory() as folder:
            replay(Path(folder), mode, (cost - 1, cost, cost + 1), violations)


if __name__ == "__main__":
    main()
