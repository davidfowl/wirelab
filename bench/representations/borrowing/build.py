"""Build the same native Blood consumer in disposable copies of the public tree."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CONSUMER = Path("bench/representations/specialize/blood")


def prepare(root, work, trial):
    for tree in (Path("src/blood"), CONSUMER):
        shutil.copytree(root / tree, work / tree,
                        ignore=shutil.ignore_patterns(".blood", "wire", "bin", "obj"))
    (work / "workspace.blood").write_text(
        f'Workspace {{ members: ["src/blood", "{CONSUMER}"] }}\n')
    # One patch uses zero context to avoid embedding unrelated lines.
    # Fail before applying any patch to a different revision of the reader.
    server = (work / "src/blood/server.blood").read_bytes()
    if sha256(server).hexdigest() != "85d5a28eb10fdcee71218cbc50987d5b6a19997fb7eb763cecaf0940ea14c5cc":
        raise ValueError("Use the reader from public commit 4a33f9f")
    if trial in ("classified", "both"):
        subprocess.run(["git", "apply", HERE.parent / "classification/blood/trial.patch"], cwd=work, check=True)
        if trial == "both":
            subprocess.run(["git", "apply", HERE.parent / "field_cost/combined.patch"], cwd=work, check=True)
    elif trial != "before":
        subprocess.run(["git", "apply", "--unidiff-zero", HERE / (trial + ".patch")], cwd=work, check=True)


def build(root, output, trial):
    dest = output / trial
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(root, work, trial)
        subprocess.run(["blood", "build", "--release", "--symbols", "-o", dest / "blood"],
                       cwd=work / CONSUMER, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("trials", nargs="+", choices=["before", "direct", "helper"])
    args = parser.parse_args()
    for trial in args.trials:
        build(args.root.resolve(), args.output.resolve(), trial)
