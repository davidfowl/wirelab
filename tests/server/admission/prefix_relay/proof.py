"""Instantiate Prefix.lean on the recorded writes and reject a rerouted suffix."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .run import FIRST, MODES, SECOND, require, validate

HERE = Path(__file__).resolve().parent


def examples(row, split=False):
    data = {k: bytes.fromhex(value) for k, _, value in row["events"]}
    p = data["downstream"][len(FIRST):]
    s = data["suffix"]
    old = data["upstream"][len(FIRST):]
    fresh = data.get("fresh", b"")
    if split:
        fresh += data["same"]
    else:
        old += data.get("same", b"")
    history = ".heldUntilEOF" if row["mode"] == "hold" else ".forwardedOnLive"
    return f"""
example : (route {history} {list(p)} {list(s)}) = ⟨{list(old)}, {list(fresh)}⟩ := by decide
example : intact {list(SECOND)} ⟨{list(old)}, {list(fresh)}⟩ := by unfold intact; decide
"""


def proof(paths):
    header = "import Prefix\nopen PrefixRelay\n"
    lines = [header]
    altered = [header]
    for path in paths:
        artifact = json.loads(path.read_text())
        for mode, row in zip(MODES, artifact["runs"], strict=True):
            require(row["mode"] == mode, "wrong mode")
            validate(row, artifact["language"])
            if mode != "stale":
                lines.append(examples(row))
            if mode == "forward":
                altered.append(examples(row, split=True))
    require(len(altered) > 1, "missing trace")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        shutil.copy(HERE / "Prefix.lean", tmp)
        (tmp / "Writes.lean").write_text("".join(lines))
        (tmp / "Split.lean").write_text("".join(altered))
        for name in ("Prefix", "Writes", "Split"):
            check = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=tmp,
                                   env=dict(os.environ, LEAN_PATH=folder), timeout=90,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if name == "Split":
                if check.returncode == 0 or check.stdout.count("is false") != 2 * (len(altered) - 1):
                    raise ValueError(check.stdout[:1200])
            elif check.returncode or "sorry" in check.stdout:
                raise ValueError(check.stdout[:1200])
    print(len(lines) - 1, "successful relay routes checked and", len(altered) - 1, "split routes rejected")


if __name__ == "__main__":
    proof([Path(arg) for arg in sys.argv[1:]])
