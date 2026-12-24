"""Check the complete reduced HTTP/1.1 framing table emitted by a candidate."""
import argparse
from hashlib import sha256
from itertools import product
import os
import re
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
INPUTS = tuple(product(("request", "response", "noBody", "handoff"),
                       ("absent", "chunked", "other", "invalid"), ("absent", "valid", "invalid")))
MODES = ("Empty", "Fixed", "Chunks", "Eof", "Switch", "Reject")


def observation(data):
    lines = data.decode("ascii").splitlines()
    if len(lines) != len(INPUTS):
        raise ValueError(f"expected {len(INPUTS)} modes, got {len(lines)}")
    for i, mode in enumerate(lines, 1):
        if mode not in MODES:
            raise ValueError(f"invalid mode on line {i}: {mode!r}")
    return lines


def compare(modes, expected):
    for i, (actual, want) in enumerate(zip(modes, expected, strict=True)):
        if actual != want:
            raise ValueError(f"line {i+1} {' '.join(INPUTS[i])}: expected {want}, got {actual}")


def table(modes):
    # All identifiers come from the fixed vocabulary above. No candidate
    # text is interpreted as Lean source.
    branches = [f"  | .{r}, .{t}, .{l} => .{m.lower()}" for (r, t, l), m in zip(INPUTS, modes)]
    return """import Policy
namespace Observed
open Wire

def choose : Role → Transfer → Length → Mode
""" + "\n".join(branches) + """

theorem agrees (r t l) : choose r t l = Wire.decide r t l := by
  cases r <;> cases t <;> cases l <;> decide

theorem requestBoundary (t l) : choose .request t l ≠ .eof := by
  rw [agrees]
  exact requestNeverEof t l

theorem conflictRejected (r t l) (ordinary : r = Role.request ∨ r = Role.response)
    (transfer : t ≠ Transfer.absent) (length : l ≠ Length.absent) :
    choose r t l = .reject := by
  rw [agrees]
  exact conflict r t l ordinary transfer length

theorem headBoundary (code : Nat) (h : code ≠ 101) (t l) :
    choose (responseRole true false code) t l = .empty := by
  rw [agrees]
  exact headResponse code h t l

theorem tunnelBoundary (code : Nat) (lo : 200 ≤ code) (hi : code < 300) (t l) :
    choose (responseRole false true code) t l = .switch := by
  rw [agrees]
  exact tunnel code lo hi t l

#print axioms agrees
#print axioms requestBoundary
#print axioms conflictRejected
#print axioms headBoundary
#print axioms tunnelBoundary
end Observed
"""


def check(paths, work):
    policy = (HERE.parent / "lean/Policy.lean").read_bytes()
    (work / "Policy.lean").write_bytes(policy)

    def lean(*args):
        return subprocess.run(["lean", *args], cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                              check=True, text=True, timeout=120, stdout=subprocess.PIPE).stdout

    lean("-o", "Policy.olean", "Policy.lean")
    expected = observation(lean("--run", "Policy.lean").encode())
    print("Policy.lean", sha256(policy).hexdigest())
    # A model requiring only rejection of conflicting fields would miss
    # this change. Demand a Lean counterexample to the complete relation.
    changed = expected.copy()
    changed[0] = "Eof"
    (work / "Changed.lean").write_text(table(changed))
    try:
        lean("Changed.lean")
    except subprocess.CalledProcessError as error:
        if not re.search(r"proved that the proposition\s+choose Role.request Transfer.absent Length.absent = .+\s+is false", error.stdout):
            raise ValueError("unexpected Lean failure\n" + error.stdout)
    else:
        raise ValueError("Lean accepted an EOF-delimited request")
    print("Lean rejected EOF on a request without framing fields.")
    for path in paths:
        data = path.read_bytes()
        modes = observation(data)
        try:
            compare(modes, expected)
        except ValueError as exc:
            raise ValueError(f"{path} {exc}") from exc
        (work / "Observed.lean").write_text(table(modes))
        output = lean("Observed.lean")
        for name in ("agrees", "requestBoundary", "conflictRejected", "headBoundary", "tunnelBoundary"):
            prefix = f"'Observed.{name}' "
            if prefix + "does not depend on any axioms" in output:
                continue
            match = re.search(re.escape(prefix) + r"depends on axioms: \[(.*?)\]", output, re.S)
            if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
                raise ValueError("unexpected assumptions for " + name + "\n" + output)
        print(path, sha256(data).hexdigest(), len(modes), "decisions agree")
        print(output, end="")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", action="store_true", help="write the input triples in order and exit")
    parser.add_argument("files", nargs="*", type=Path, help="one file of observed modes per implementation")
    args = parser.parse_args()
    if args.inputs == bool(args.files):
        parser.error("supply --inputs or one or more observation files")
    if args.inputs:
        for triple in INPUTS:
            print(*triple)
    else:
        try:
            with tempfile.TemporaryDirectory() as directory:
                check(args.files, Path(directory))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        except subprocess.CalledProcessError as exc:
            parser.error(exc.stdout)
