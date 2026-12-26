"""Instantiate the timing bounds with each failed whole GET in the saved run."""
import gzip
import json
from pathlib import Path
import subprocess
import tempfile

from .report import ARCHIVE, HERE, MS, events, replay, require


def literal(value):
    if type(value) is not int or not 0 < value < 1 << 64:
        raise ValueError("expected a positive monotonic sample")
    return str(value)


def check():
    replay(ARCHIVE)
    source = (HERE / "Timing.lean").read_text() + "\nopen BloodBusy\n"
    with gzip.open(ARCHIVE, "rt") as stream:
        next(stream)
        for number, trace in enumerate(map(json.loads, stream), 1):
            for peer in trace["clients"]:
                if "failure" not in peer:
                    continue
                require(not trace["split"], "whole GETs only")
                prev, attempt = peer["sends"][-2:]
                verified = peer["replies"][-1]
                p, a, v = map(literal, (prev, attempt, verified))
                # Work in nanoseconds. Strictly before the attempt excludes equality.
                latest = attempt - 100 * MS - 1
                earliest_overlap = max(0, verified - latest)
                name = f'run{number}peer{peer["port"]}'
                print(name, "minimum idle before verification", earliest_overlap,
                      "maximum previous attempt to idle", latest - prev, "ns")
                source += f"""
theorem {name} (m s r : Nat) (h : fits {p} m s r {a}) :
    {earliest_overlap} ≤ {v} - m ∧ m - {p} ≤ {latest - prev} :=
  bounds {p} m s r {v} {a} h (by decide)
#print axioms {name}
"""
                if trace["logged"]:
                    own = events(trace["events"])[peer["port"]]
                    [choice] = [e for e in own if e.name == "selected"]
                    [retire] = [e for e in own if e.name == "retire"]
                    m, s, r = map(literal, (choice.value, choice.ns, retire.ns))
                    source += f"""
example : fits {p} {m} {s} {r} {a} := by unfold fits floorNs; decide
"""
                else:
                    # No worker samples. Witness feasibility and reject even
                    # one ns later than the proposed last possible mark.
                    source += f"""
example : ∃ s r, fits {p} {latest} s r {a} :=
  (possible _ _ _).mpr (by unfold floorNs; decide)
example : ¬ ∃ s r, fits {p} {latest + 1} s r {a} := by
  rw [possible]
  unfold floorNs
  decide
"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "Recorded.lean")
        path.write_text(source)
        proc = subprocess.run(["lean", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, timeout=120)
        print(proc.stdout, end="")
        require(proc.returncode == 0 and "sorryAx" not in proc.stdout, "timing proof failed")


if __name__ == "__main__":
    check()
