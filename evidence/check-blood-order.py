"""Vary build history in fresh workspaces with the same listener callers.

Blood lint follows exports into other workspace members. Include the public
library checks, the example and the endpoint benchmark, which between them call
every export, in every trial so only build history or copy order changes.
Keep reporting each binary separately, even when its hash differs.
"""
from pathlib import Path
import hashlib
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = "src/blood"
CALLERS = ("tests/library/blood", "examples/blood", "bench/representations/endpoints/blood")
MEMBERS = (LIBRARY, *CALLERS)
TRIALS = {
    "plain": (),
    "checked": ("check", "lint"),
    "late-file": ("check", "lint"),
    "check": ("check",),
    "lint": ("lint",),
}


def build(work, name, actions):
    (work / "workspace.blood").write_text(
        "Workspace { members: [%s] }\n" % ", ".join(f'"{member}"' for member in MEMBERS)
    )
    for member in MEMBERS:
        (work / member).mkdir(parents=True)
        sources = sorted((ROOT / member).glob("[!.]*.blood"))
        if name == "late-file" and member == LIBRARY:
            late = ROOT / member / "request_once.blood"
            sources.remove(late)
            sources.append(late)
        for source in sources:
            shutil.copyfile(source, work / member / source.name)

    package = work / LIBRARY
    for action in actions:
        subprocess.run(["blood", action], cwd=package, check=True)
    subprocess.run(["blood", "build", "-o", "wire"], cwd=package, check=True)
    data = (package / "wire").read_bytes()
    print(name, len(data), hashlib.sha256(data).hexdigest(), flush=True)


if __name__ == "__main__":
    print(f"Fresh workspaces with {LIBRARY} and its callers {', '.join(CALLERS)}", flush=True)
    for name, actions in TRIALS.items():
        with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
            build(Path(tmp), name, actions)
