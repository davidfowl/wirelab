"""Build both public examples from the same sources in a disposable workspace."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def probe(target, scalar, out):
    # Keep the scan under test independent of transport and route dispatch.
    with TemporaryDirectory() as temp:
        package = Path(temp)
        (package / "package.blood").write_text('Package { name: "wire", entry: "wire.main" }\n')
        source = target[:target.index("priv fn dotted_tail(")]
        source += scalar + (HERE / "probe.blood.in").read_text()
        (package / "probe.blood").write_text(source)
        subprocess.run(["blood", "build", "-o", out / "probe"], cwd=package, check=True)


def build(work, out, patch):
    for package in ("src/blood", "examples/blood"):
        (work / package).mkdir(parents=True)
        for src in (ROOT / package).glob("*.blood"):
            if src.is_file():
                shutil.copyfile(src, work / package / src.name)
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
    lib = work / "src/blood"
    app = work / "examples/blood"
    source = (lib / "target.blood").read_text()
    start = source.index("priv fn component(")
    end = source.index("priv fn dotted_tail(")
    scalar = source[start:end].replace("fn component(", "fn scalar_component(", 1)
    for variant in ("baseline", "candidate"):
        if variant == "candidate":
            subprocess.run(["git", "apply", str(patch)], cwd=work, check=True)
            if (lib / "target.blood").read_text() == source:
                raise RuntimeError("patch skipped, set TMPDIR outside the repository")
        binary = out / variant
        subprocess.run(["blood", "check"], cwd=app, check=True)
        subprocess.run(["blood", "build", "-o", binary], cwd=app, check=True)
        print(variant, hashlib.sha256(binary.read_bytes()).hexdigest(), flush=True)
    # Add the old predicate to the test package only after both native builds.
    oracle = (HERE / "oracle.blood.in").read_text()
    (lib / "scan_tests.blood").write_text("namespace wire\n\n" + scalar + oracle)
    subprocess.run(["blood", "test", "-k", "path scan"], cwd=lib, check=True)
    return (lib / "target.blood").read_text(), scalar


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--variant", choices=("prefix", "membership"), default="prefix")
    args = parser.parse_args()
    patch = HERE / ("candidate.patch" if args.variant == "prefix" else "membership.patch")
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as work:
        target, original = build(Path(work), args.output.resolve(), patch)
    probe(target, original, args.output.resolve())
