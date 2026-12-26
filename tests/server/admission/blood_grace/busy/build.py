"""Build logged and ordinary eight-worker Blood servers for the busy schedule."""
from pathlib import Path
import shutil
import subprocess

from .. import build as parent
from ...blood_timing import probe


def build(work: Path, arm: str, logged: bool) -> Path:
    if arm not in ("stock", "ranked"):
        raise ValueError(arm)
    if logged:
        return parent.build(work, arm)

    work = work.resolve()
    for tree in ("src/blood", probe.HELLO):
        dest = work / tree
        dest.mkdir(parents=True)
        for file in (probe.ROOT / tree).glob("[!.]*.blood"):
            shutil.copy(file, dest)
    (work / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{probe.HELLO}"] }}\n')
    lib = work / "src/blood"
    if "pub workers: u16 = 8," not in (lib / "listener.blood").read_text():
        raise ValueError("Expected eight workers")
    if arm == "ranked":
        # The shared transformation also decodes the logged selection stamp.
        # Satisfy that one replacement in a comment removed before compilation.
        path = lib / "idle.blood"
        marker = "\n// let stamp = times[index].load(.SeqCst)"
        path.write_text(path.read_text() + marker + "\n")
        parent.grace(lib, ranked=True)
        path.write_text(probe.change(path.read_text(), marker + " / 2\n", ""))
    app = work / probe.HELLO
    subprocess.run(["blood", "build", "-o", "hello"], cwd=app, check=True, timeout=300)
    return app / "hello"
