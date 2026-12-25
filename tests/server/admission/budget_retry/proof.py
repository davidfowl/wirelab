"""Check the retry proof and replace only the lost-CAS branch in memory."""
import argparse
import json
from pathlib import Path
import subprocess


def check(source):
    return subprocess.run(["lean", "--stdin"], input=source, text=True, timeout=120,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def examples(path):
    from tests.server.admission.budget_retry.run import replay
    replay(path)
    lines = ["open BudgetRetry"]
    for line in path.read_text().splitlines():
        row = json.loads(line)
        if row["variant"] != "retry":
            continue
        wire = row["wire"]
        actual = [int(e.split()[1]) for e in row["events"] if e.startswith("observed ")]
        grant = "true" if wire["first"] == 100 else "false"
        lines.append(f'example : run 2 {wire["capacity"]} {actual} = ⟨{grant}, {wire["remaining"]}⟩ := by decide')
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path(__file__).with_name("results.jsonl"))
    args = parser.parse_args()
    source = Path(__file__).with_name("Retry.lean").read_text()
    baseline = check(source + "\n" + examples(args.path))
    if baseline.returncode or "sorry" in baseline.stdout:
        raise ValueError(baseline.stdout)
    print(baseline.stdout, end="")

    branch = "else run bytes actual rest"
    if source.count(branch) != 1:
        raise ValueError("expected exactly one retry branch")
    altered = source.replace(branch, "else ⟨false, actual⟩")
    # Keep the debit accounting check separate. A build or syntax failure
    # on its own cannot establish that the fit obligation caught the change.
    prefix, marker, _ = altered.partition("theorem linearizes")
    if not marker:
        raise ValueError("missing decision theorem")
    accounting = check(prefix + """
example : run 2 4 [1] = ⟨false, 1⟩ := by decide
example : ∀ c : Nat, 5 ≤ c →
    conserved 2 (c - 3) (run 2 c [c - 3]) := by
  intro c h
  have enough : 2 ≤ c := by omega
  have changed : c - 3 ≠ c := by omega
  simp [run, enough, changed, conserved]
end BudgetRetry
""")
    if accounting.returncode or "sorry" in accounting.stdout:
        raise ValueError(accounting.stdout)
    result = check(altered)
    failures = [f"run 2 {c} [{c - 3}] = {{ granted := true, remaining := {c - 5} }}\nis false"
                for c in (5, 6)]
    if result.returncode != 1 or not all(line in result.stdout for line in failures):
        raise ValueError("expected both fitting examples to fail:\n" + result.stdout)
    print("Immediate refusal conserved bytes and passed capacity 4. Lean rejected capacities 5 and 6.")


if __name__ == "__main__":
    main()
