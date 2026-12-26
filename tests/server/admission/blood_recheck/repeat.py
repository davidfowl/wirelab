"""Compare native Blood listener builds without the probe or a shared project store."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from .run import ROOT


def build(folder):
    manifest = ROOT / "workspace.blood"
    parts = json.loads(manifest.read_text().split("members:", 1)[1].split("}", 1)[0])
    for part in parts:
        target = folder / part
        target.mkdir(parents=True)
        for source in (ROOT / part).glob("[!.]*.blood"):
            shutil.copy(source, target)
    shutil.copy(manifest, folder)
    app = folder / "examples/blood"
    subprocess.run(["blood", "build", "-o", "hello"], cwd=app, check=True, timeout=300)
    return (app / "hello").read_bytes()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        a = build(Path(tmp) / "first")
        b = build(Path(tmp) / "another-root")
        if not a or a != b:
            raise ValueError("Blood listener builds differ")
        print("two identical native listeners", hashlib.sha256(a).hexdigest(), len(a))
