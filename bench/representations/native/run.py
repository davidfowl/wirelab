"""Drive the existing endpoint checks and timing workloads in fresh processes."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

STUDIES = ("storage", "classification", "fragments", "lifetime")
SINGLE = ("small", "wide", "absent", "one", "large", "fixed", "many", "echo")


def command(module, *args):
    return [sys.executable, "-B", "-m", "bench.representations." + module, *map(str, args)]


def checks(root, engine):
    for name in STUDIES:
        study = root / name
        for version in ("before", "after"):
            yield command("specialize.check", study / version, engine)
        yield command("paths.check", study, engine)
    yield command("fragments.run", root / "fragments", "check", "--engine", engine)


def workloads(root, engine, smoke):
    ordinary, longer = (8, 8) if smoke else (64, 128)
    storage = root / "storage"
    pair = (storage / "before", storage / "after", "--engines", engine)
    yield storage / "serial.csv", command("storage.run", *pair, "--cases", *SINGLE, "--rounds", ordinary)
    yield storage / "mixed.csv", command("storage.mixed", *pair, "--cases", "mixed", "--rounds", longer)
    for name, modes in (("classification", ("serial", "pipeline", "split")),
                        ("fragments", ("serial", "pipeline"))):
        for mode in modes:
            rounds = longer if mode == "pipeline" else ordinary
            yield root / name / (mode + ".csv"), command(
                name + ".run", root / name, mode, "--engine", engine, "--rounds", rounds)
    yield root / "lifetime/serial.csv", command(
        "native.run", root / "lifetime", "--lifetime", *options(engine, smoke))


def options(engine, smoke):
    return (["--compat"] if engine == "rust" else []) + (["--smoke"] if smoke else [])


def lifetime(root, engine, smoke):
    # lifetime.run uses the name "rattle" for its rustc binary. Keep "rust"
    # throughout this collection so compatibility rows can never pass as native.
    from bench.representations.lifetime import run
    if engine == "rust":
        run.CASES["rust"] = run.CASES["rattle"]
    run.compare(root, engine, 8 if smoke else 64)


def collect(root, engine, smoke, check_only):
    for cmd in checks(root, engine):
        subprocess.run(cmd, check=True)
    if check_only:
        return
    jobs = list(workloads(root, engine, smoke))
    for dest, _ in jobs:
        if dest.exists():
            raise FileExistsError(dest)
    for dest, cmd in jobs:
        print("Measuring", dest.relative_to(root), flush=True)
        with TemporaryDirectory(dir=dest.parent) as scratch:
            tmp = Path(scratch) / dest.name
            with tmp.open("w") as samples:
                subprocess.run(cmd, stdout=samples, check=True)
            tmp.rename(dest)
    subprocess.run(command("native.report", root, *options(engine, smoke)), check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--compat", action="store_true", help="run rustc binaries only")
    parser.add_argument("--smoke", action="store_true", help="short compatibility check")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true")
    mode.add_argument("--lifetime", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not __debug__ or (args.smoke and not args.compat):
        parser.error("enable assertions and use --smoke only with --compat")
    engine = "rust" if args.compat else "native"
    if args.lifetime:
        lifetime(args.root.resolve(), engine, args.smoke)
    else:
        collect(args.root.resolve(), engine, args.smoke, args.check_only)
