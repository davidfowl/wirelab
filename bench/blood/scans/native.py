"""Compile the two measured predicates into native Blood benchmarks."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.blood.scans.build import HERE, ROOT
from bench.blood.scans.run import workloads


def cases(directory):
    template = (HERE / "native.blood.in").read_text()
    functions, checks = [], []
    for case, (target, cut) in workloads().items():
        if cut is not None:
            continue  # Two socket writes still produce one contiguous target.
        functions.append(template.replace("@CASE@", case).replace("@TARGET@", target.decode("ascii")))
        checks.append(f"bench_{case}\t{len(target)}\n")
    (directory / "sums.tsv").write_text("".join(checks))
    return "\n".join(functions)


def check_snapshot(path, samples):
    # Require all five cases even if a toolchain silently skips a function.
    rows = json.loads(path.read_text())["rows"]
    expected = {f"bench_{name}": len(target) for name, (target, cut) in workloads().items()
                if cut is None}
    observed = {row["name"].split(".")[-1]: row["ck"] for row in rows}
    if observed != expected or len(rows) != len(expected):
        raise ValueError(f"incorrect native benchmark coverage or checksums in {path}")
    if any(len(row["batch_ns"]) != samples or row["ips"] <= 0 for row in rows):
        raise ValueError(f"incomplete native samples in {path}")


def run(work, args):
    target = work / "src/blood/target.blood"
    target.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "src/blood/target.blood", target)
    benches = cases(work)
    for name in ("baseline", "membership"):
        if name == "membership":
            subprocess.run(["git", "apply", HERE / "membership.patch"], cwd=work, check=True)
        source = target.read_text()
        if ("PATH_BYTES.contains(c)" in source) != (name == "membership"):
            raise RuntimeError("unexpected target predicate")
        package = work / name
        package.mkdir()
        (package / "package.blood").write_text('Package { name: "wire" }\n')
        (package / "scan.blood").write_text(source[:source.index("priv fn dotted_tail(")] + benches)
        command = ["blood", "bench", "--samples", str(args.samples), "--min-ms", str(args.min_ms),
                   "--warmup-ms", str(args.warmup_ms), "--sums", work / "sums.tsv",
                   "--save", args.output / (name + ".jsonl")]
        if name == "membership":
            command.extend(["--compare", args.output / "baseline.jsonl"])
        print(name, flush=True)
        result = subprocess.run(command, cwd=package)
        if result.returncode:
            raise SystemExit(result.returncode)  # Keep the native regression verdict.
        check_snapshot(args.output / (name + ".jsonl"), args.samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--samples", type=int, default=15)
    parser.add_argument("--min-ms", type=int, default=75)
    parser.add_argument("--warmup-ms", type=int, default=15)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    if any((args.output / (name + ".jsonl")).exists() for name in ("baseline", "membership")):
        parser.error("use a fresh directory to keep previous snapshots separate")
    with TemporaryDirectory() as temp:
        run(Path(temp), args)
