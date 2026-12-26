"""Check pre-attempt retirement timing for every failed whole GET."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from .report import HERE, floor, replay


def claim(budget, ns):
    if len(ns) not in (6, 9) or any(type(x) is not int or not 0 <= x < 2**63 for x in [budget, *ns]):
        raise ValueError("expected six or nine unsigned clock samples")
    prev, verified, attempt, waiter, sent, failed, *worker = ns
    if not prev <= verified <= attempt <= sent <= failed:
        raise ValueError("inconsistent client timeline")
    args = f"{budget} {prev} {verified} {attempt} {waiter}"
    possible = max(prev + budget, waiter) < attempt
    # Include the negative statement at equality. Neither case asserts that
    # a worker actually selected this connection without a matching log.
    negation = "" if possible else "¬ "
    proof = f"""
example : {negation}(∃ m s r, Before {args} m s r) := by
  rw [unlogged]
  decide
"""
    if not worker:
        return proof, "feasible" if possible else "infeasible"
    mark, selected, retired = worker
    if retired >= attempt:
        relation, order = ("=", "at") if retired == attempt else (">", "after")
        proof += f"""
example : {prev} ≤ {mark} ∧ {mark} + {budget} ≤ {selected} ∧
    {waiter} ≤ {selected} ∧ {selected} ≤ {retired} ∧ {retired} {relation} {attempt} := by decide
example : ¬ Before {args} {mark} {selected} {retired} := by
  unfold Before
  decide
"""
        # The final empty receive may precede its retirement log entry.
        return proof, f"retirement marker {order} attempt"
    overlap = max(0, budget + 1 - (attempt - verified))
    proof += f"""
example : Before {args} {mark} {selected} {retired} := by
  unfold Before
  decide

example : {overlap} ≤ {verified} - {mark} :=
  (overlap {args} {mark} {selected} {retired} (by unfold Before; decide)).1
"""
    return proof, "observed before attempt"


def check(path):
    source = [(HERE / "Flight.lean").read_text(), "open Flight"]
    results = []
    for launch, row in enumerate(replay(path), 1):
        if row["split"]:
            continue
        for loss in row["losses"]:
            proof, result = claim(floor(row), loss["ns"])
            source.append(proof)
            results.append((launch, loss["client"], loss["number"], result))
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "Recorded.lean").write_text("\n".join(source) + "\n")
        proc = subprocess.run(["lean", "Recorded.lean"], cwd=tmp, timeout=120,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if proc.returncode or "sorry" in proc.stdout:
            raise ValueError(proc.stdout)
    for launch, client, number, result in results:
        print(f"launch {launch}, client {client}, follow-up {number}: {result}")
    print("Lean checked", len(results), "whole GET losses")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=HERE / "results.jsonl")
    check(parser.parse_args().path)
