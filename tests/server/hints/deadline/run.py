"""Replay the deadline boundary from a TLC counterexample on the .NET writer."""
import hashlib
from itertools import combinations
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
DELAYS = [stages for size in (1, 2) for stages in combinations(STEPS, size)]
LIMIT = 3


def model(renew, delay=(), costs=(), *, buffered=False, fair=True, late=False):
    stages = "{" + ", ".join(f'"{step}"' for step in delay) + "}"
    selected = "{" + ", ".join(map(str, costs)) + "}"
    config = (HERE / "Deadline.cfg").read_text()
    for key, value in (('Renew = "never"', f'Renew = "{renew}"'),
                       ('Delay = {}', f'Delay = {stages}'),
                       ('Costs = {}', f'Costs = {selected}'),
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
        # TLC extracts its standard modules to java.io.tmpdir. Parallel
        # replays must not remove each other's modules on exit.
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx512m", "-XX:+UseParallelGC", "-cp", str(JAR),
             "tlc2.TLC", "-workers", "1", "-fp", "0", "Deadline"],
            cwd=folder, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    log = result.stdout
    if not fair:
        if not result.returncode or "Temporal properties were violated" not in log or "Stuttering" not in log:
            raise RuntimeError(log[-3000:])
        print("Without weak fairness, stuttering violates Progress.")
        return log
    expected = "Invariant NoLateWrite is violated" if late else "No error has been found"
    if expected not in log or (result.returncode != 0) != late:
        raise RuntimeError(log[-3000:])
    stats = [line for line in log.splitlines() if "distinct states found" in line][-1]
    print(renew, delay, costs, expected, stats)
    return boundary(log, delay, renew, costs[0]) if late else None


def boundary(log, delay, renew, cost):
    states = re.split(r"^State \d+: <", log, flags=re.M)[1:]
    actions = [s.split()[0] for s in states]
    decision = states[-1]
    if actions != ["Initial", "Pipeline", "ForwardRequest", "ForwardRequest", "WriteHint",
                   "FlushHint", "Callback", "Generate", "WriteFinal"]:
        raise ValueError(actions)
    values = {name: int(value) for name, value in
              re.findall(r"\b(cost|origin|elapsed|forwarded) = (\d+)", decision)}
    charged = set(delay)
    origin = len(charged.intersection(STEPS[:STEPS.index(renew) + 1]))
    if values != {"cost": cost, "elapsed": len(delay) + cost, "origin": origin, "forwarded": 2}:
        raise ValueError(decision)
    for i, state in enumerate(states[4:7]):
        tick = len(charged.intersection(STEPS[:i + 1]))
        start = origin if i >= STEPS.index(renew) else 0
        stages = re.search(r'delay = \{([^}]*)\}', state)
        if (not stages or set(re.findall(r'"(\w+)"', stages[1])) != charged or
                f"elapsed = {tick}" not in state or f"origin = {start}" not in state):
            raise ValueError(state)
    print(" -> ".join(actions), values)
    return values["cost"]


def costs(delay):
    # Preserve 1..3 for single delays. Two early ticks need a zero-cost
    # control to finish just before the original deadline.
    return range(2 - len(delay), LIMIT + 1)


def counterexamples(mode):
    violations = set()
    for delay in DELAYS:
        # A reset discards exactly the ticks through the reset stage.
        remaining = sum(STEPS.index(step) > STEPS.index(mode) for step in delay)
        passing = []
        for cost in costs(delay):
            if remaining + cost < LIMIT <= len(delay) + cost:
                # TLC stops at the first violation. Isolate each cost, including
                # the second late write possible after discarding both ticks.
                witness = model(mode, delay, (cost,), buffered=True, late=True)
                violations.add((delay, witness))
            else:
                passing.append(cost)
        model(mode, delay, passing, buffered=True)
    return violations


def replay(work, mode, violations):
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
    shutil.copy(ROOT / "tests/library/csharp/TestConnection.cs", project)
    shutil.copy(HERE / "Program.cs.in", project / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "--disable-build-servers"],
                   cwd=project, check=True, timeout=180)
    probe = project / "bin/Release/net11.0/AllocationProbe.dll"
    cases = [(delay, cost) for delay in DELAYS for cost in costs(delay)]
    args = [f"{'+'.join(delay)}:{cost}" for delay, cost in cases]
    rows = subprocess.check_output(["dotnet", probe, *args],
                                   cwd=project, text=True, timeout=60).splitlines()
    expected = []
    for delay, cost in cases:
        completes = len(delay) + cost < LIMIT or (delay, cost) in violations
        outcome = "103,200,200 2 completed" if completes else "103 1 timeout"
        expected.append(f"{'+'.join(delay)} {cost} {outcome}")
    if rows != expected:
        raise AssertionError((mode, expected, rows))
    print(mode, len(rows), "observations matched,", len(violations), "late writes")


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
    for mode in (shared, restart, "flush", "write"):
        violations = set() if mode == shared else counterexamples(mode)
        with tempfile.TemporaryDirectory() as folder:
            replay(Path(folder), mode, violations)


if __name__ == "__main__":
    main()
