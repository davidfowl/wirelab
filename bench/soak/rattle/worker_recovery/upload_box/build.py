"""Build a disposable native Rattle counter probe from pinned tracked sources."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

PIN = "e97c19116c06a5eaff883df6c3e7c0f90c47b65a"
COMPILER = "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0"
PATCH = Path(__file__).with_name("meter.patch").resolve()


def build(destination):
    compiler = Path("../.tools/rattle/rattle/build/rattle")
    if sha256(compiler.read_bytes()).hexdigest() != COMPILER:
        raise ValueError("unexpected native compiler")
    destination.mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=Path.cwd().parent) as folder:
        data = subprocess.check_output(["git", "archive", PIN, "src/rattle"])
        subprocess.run(["tar", "-xC", folder], input=data, check=True)
        subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i", str(PATCH)], cwd=folder, check=True)
        project = Path(folder) / "src/rattle"
        cache = Path(os.environ["XDG_CACHE_HOME"]) / "bazel"
        subprocess.run(["bazel", f"--output_user_root={cache}", f"--output_base={cache}/paths",
                        "--batch", "build", ":box_probe"], cwd=project, check=True)
        shutil.copy(project / "bazel-bin/box_probe", destination / "box_probe")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
