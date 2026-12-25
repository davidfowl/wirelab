"""Replay the verified single-slot observations in Lean 4."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.library import busy_timeline as timeline, idle_slots
from tests.server.admission.cancel_window.validate import check

HERE = Path(__file__).resolve().parent


def read(root, mode):
    folder = root / mode
    trace = json.loads((folder / "clients.json").read_text())
    rows = list(timeline.events(folder / "server.log"))
    if trace["mode"] != mode:
        raise ValueError("wrong capture")
    return check(trace, rows), rows


def replay(root):
    window, rows = read(root, "window")
    late, _ = read(root, "late")
    cancel, start, sent, peek, logged = (window[key] for key in
                                        ("read_cancel", "follow", "sent", "peek", "shutdown"))
    lc, lr, close, follow = (late[key] for key in ("read_cancel", "shutdown", "close", "follow"))
    expected, matched = len(idle_slots.GET), timeline.one(rows, "peek").value
    if any(type(n) is not int or n < 0 for n in
           (cancel, start, sent, peek, logged, lc, lr, close, follow, expected, matched)):
        raise ValueError("invalid clock sample or byte count")

    # Check that at least one compatible history exists, then bound every
    # compatible history. Use the same terms for a deliberately short peek.
    times = f"{cancel} {start} {sent} {logged}"
    source = f"""import Window
open CancelWindow
example : possible {times} {peek} {peek} ∧ observed {expected} {matched} {peek} {peek} {peek} := by
  unfold possible observed
  decide
example : ∃ stopped early late,
    possible {times} early stopped ∧ possible {times} late stopped ∧
    {cancel} < early ∧ early < stopped ∧ stopped < late ∧
    ({start} + 3 ≤ {logged} → late ≤ {logged}) :=
  ambiguous {times} (by decide) (by decide) (by decide)
example : ∀ stopped : Nat, {lc} ≤ stopped → stopped ≤ {lr} → stopped < {follow} :=
  late {lc} {lr} {close} {follow} (by decide) (by decide)
"""

    def bounds(count):
        return f"""example (arrival stopped : Nat)
    (history : possible {times} arrival stopped)
    (sample : observed {expected} {count} {peek} arrival stopped) :
    {cancel} < arrival ∧ {start} ≤ arrival ∧ arrival ≤ {peek} ∧
    {peek} ≤ stopped ∧ stopped ≤ {logged} ∧
    0 < ({peek - start} : Nat) ∧ 0 < ({start - cancel} : Nat) ∧ {start - cancel} ≤ arrival - {cancel} ∧
    arrival - {cancel} ≤ {peek - cancel} ∧ {peek - cancel} ≤ stopped - {cancel} ∧
    stopped - {cancel} ≤ {logged - cancel} :=
  window {times} {expected} {count} {peek} (by decide) (by decide)
    (by decide) (by decide) arrival stopped history sample
"""

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "Window.lean", work)
        (work / "Replay.lean").write_text(source + bounds(matched))
        (work / "Short.lean").write_text("import Window\nopen CancelWindow\n" + bounds(expected - 1))
        for name in ("Window", "Replay", "Short"):
            result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                                    env=dict(os.environ, LEAN_PATH=tmp), timeout=120,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if name == "Short":
                if result.returncode != 1 or f"{expected - 1} = {expected}" not in result.stdout:
                    raise ValueError("expected short peek rejection: " + result.stdout)
            elif result.returncode or "sorry" in result.stdout:
                raise ValueError(result.stdout)
    print(f"Lean checked ns since read_cancel: arrival [{start - cancel}, {peek - cancel}], "
          f"shutdown [{peek - cancel}, {logged - cancel}]. "
          f"Checked ambiguity without peek, late send and rejection of {expected - 1}/{expected} bytes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE / "fixtures")
    if not __debug__:
        parser.error("enable assertions")
    replay(parser.parse_args().root)
