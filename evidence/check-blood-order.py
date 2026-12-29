"""Vary build history in fresh workspaces with the same listener callers.

Blood lint follows exports into other workspace members. Copy every member of
the real workspace in every trial, so that each export keeps its callers and only
build history or copy order changes.
Keep reporting each binary separately, even when its hash differs.
"""
from pathlib import Path
import hashlib
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = "src/blood"
MEMBERS = re.findall(r'"([^"]+)"', (ROOT / "workspace.blood").read_text())
assert LIBRARY in MEMBERS and len(MEMBERS) > 1
TRIALS = {
    "plain": (),
    "checked": ("check", "lint"),
    "late-file": ("check", "lint"),
    "check": ("check",),
    "lint": ("lint",),
}


def build(work, name, actions):
    shutil.copyfile(ROOT / "workspace.blood", work / "workspace.blood")
    for member in MEMBERS:
        # A package may name a folder of sources, as src/tls does.
        sources = sorted(source for source in (ROOT / member).rglob("*.blood")
                         if not any(part.startswith(".") for part in source.relative_to(ROOT).parts))
        if name == "late-file" and member == LIBRARY:
            late = ROOT / member / "request_once.blood"
            sources.remove(late)
            sources.append(late)
        for source in sources:
            copy = work / source.relative_to(ROOT)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy)

    package = work / LIBRARY
    for action in actions:
        subprocess.run(["blood", action], cwd=package, check=True)
    subprocess.run(["blood", "build", "-o", "wire"], cwd=package, check=True)
    data = (package / "wire").read_bytes()
    print(name, len(data), hashlib.sha256(data).hexdigest(), flush=True)


if __name__ == "__main__":
    print(f"Fresh copies of the workspace with its {len(MEMBERS)} members", flush=True)
    for name, actions in TRIALS.items():
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            build(Path(tmp), name, actions)
