"""Check all three capacities, including faults that escape at capacity four."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[4] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def witness(output, capacity, violation):
    # With three taking first, both observations predate the first debit.
    steps = ["Initial", "Load", "Load", "Debit"]
    balances = [capacity] * 3 + [capacity - 3]
    if violation == "Accounting":
        steps.append("Debit")
        balances.append(capacity - 2)
        final = ('"held"', '"held"')
    elif violation == "Justified":
        steps.append("Lose")
        balances.append(capacity - 3)
        final = ('"refused"', '"held"')
    else:
        steps.extend(["Lose", "Release", "Lose"])
        balances.extend([capacity - 3, capacity, capacity])
        final = ('"trying"', '"returned"')
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    observed = [int(n) for n in re.findall(r"^/\\ free = (\d+)$", output, re.M)]
    phases = re.findall(r'^/\\ phase = \(2 :> ("\w+") @@ 3 :> ("\w+")\)$', output, re.M)
    if actions != steps or observed != balances or phases[-1] != final:
        raise ValueError(output[-3000:])
    return " -> ".join(f"{step}({free} free)" for step, free in zip(actions, observed, strict=True))


def check(case):
    capacity, fault, violation = case
    config = (HERE / "BudgetRetry.cfg").read_text()
    config = config.replace("Capacity = 5", f"Capacity = {capacity}").replace('"none"', f'"{fault}"')
    if violation == "OneLoss":
        config += "INVARIANT OneLoss\n"
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "BudgetRetry.tla", folder)
        Path(folder, "BudgetRetry.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "BudgetRetry"], cwd=folder,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    output = result.stdout
    expected = f"Invariant {violation} is violated" if violation else "No error has been found"
    if expected not in output or (result.returncode == 0) != (violation is None):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    trace = witness(output, capacity, violation) if violation else ""
    return f"{capacity} {fault}: {expected}. {counts}" + ("\n" + trace if trace else "")


def main():
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    cases = []
    for capacity in (4, 5, 6):
        cases.append((capacity, "none", None))
        # At four either caller leaves too little for the other. Refusal
        # after a lost compare-exchange is justified in this bounded case.
        cases.append((capacity, "stop", None if capacity == 4 else "Justified"))
        cases.append((capacity, "stale", "Accounting"))
    cases.append((5, "none", "OneLoss"))
    with ThreadPoolExecutor(2) as pool:
        for line in pool.map(check, cases):
            print(line, flush=True)


if __name__ == "__main__":
    main()
