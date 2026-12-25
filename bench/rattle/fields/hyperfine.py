"""Measure complete, verified native writer processes in both command orders."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile

from run import CASES, FIXED_BYTES, WIDTHS

# Linux x86-64 musl release. See hyperfine/README.md for the archive digest.
HYPERFINE_SHA256 = "eaec69afd9cf7edb2ff1f84af0e8f2d47903f2f956301cd42a80b66a3f629296"
COUNT = 16_384
WARMUP = 1
RUNS = 5
METRICS = ("time_wall_clock", "time_cpu", "time_user", "time_system", "memory_peak_resident")


def stage(source, target):
    source = source.resolve()
    image = source.read_bytes()
    if image != source.with_suffix(".verdict").read_bytes():
        raise ValueError(f"{source} differs from its verdict")
    target.write_bytes(image)
    target.chmod(0o700)
    return hashlib.sha256(image).hexdigest()


def preflight(path):
    # Check the entire correctness transcript and every deterministic CSV byte.
    report = subprocess.check_output([path, "0"], timeout=120)
    if report != f"{CASES} response field checks passed\n".encode():
        raise ValueError(f"{path} unexpected check result {report!r}")
    sample = subprocess.check_output([path, "1"], timeout=120).decode("ascii")
    expected = "width,count,response_bytes,elapsed_ns\n"
    for width, row in zip(WIDTHS, sample.splitlines()[1:], strict=True):
        ns = int(row.rsplit(",", 1)[-1])
        if ns <= 0:
            raise ValueError(f"{path} invalid elapsed time")
        expected += f"{width},1,{FIXED_BYTES + width},{ns}\n"
    if sample != expected:
        raise ValueError(f"{path} mismatched workload or response sizes")
    print(path.name, report.decode().strip(), flush=True)


def validate(block, commands):
    if block["schema_version"] != 2 or block["metadata"]["hyperfine_version"] != "2.0.0":
        raise ValueError("unexpected Hyperfine format")
    for command, result in zip(commands, block["results"], strict=True):
        rows = result["measurements"]
        if result["command"] != command or len(rows) != RUNS or any(r["exit_code"] != 0 for r in rows):
            raise ValueError(f"incomplete or failed run of {command}")
        for metric in METRICS:
            unit = "byte" if metric == "memory_peak_resident" else "second"
            samples = [r[metric] for r in rows]
            values = [s["value"] for s in samples]
            summary = result["summary"][metric]
            if (any(s["unit"] != unit for s in samples) or summary["unit"] != unit
                    or any(not math.isfinite(v) or v < 0 for v in values)
                    or (metric not in ("time_user", "time_system") and min(values) == 0)
                    or summary["count"] != RUNS or summary["median"] != median(values)):
                raise ValueError(f"invalid {metric} data for {command}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hyperfine", type=Path)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tool = args.hyperfine.resolve()
    if hashlib.sha256(tool.read_bytes()).hexdigest() != HYPERFINE_SHA256:
        parser.error("expected the pinned Hyperfine 2.0.0 executable")
    if args.output.exists():
        parser.error("choose a new output file")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        binaries = {"before": stage(args.before, root / "before"),
                    "after": stage(args.after, root / "after")}
        if binaries["before"] == binaries["after"]:
            parser.error("identical writer executables")
        for name in binaries:
            preflight(root / name)
        blocks = []
        for order in (list(binaries), list(reversed(binaries))):
            commands = [f"./{name} {COUNT}" for name in order]
            output = root / f"{order[0]}.json"
            subprocess.run([tool, "--shell=none", "--warmup", str(WARMUP), "--runs", str(RUNS),
                            "--metrics", ",".join(METRICS), "--export-json", output, *commands],
                           cwd=root, check=True, timeout=300)
            block = json.loads(output.read_text())
            validate(block, commands)
            blocks.append(block)
        record = dict(hyperfine_sha256=HYPERFINE_SHA256, writer_sha256=binaries,
                      affinity=sorted(os.sched_getaffinity(0)), warmup=WARMUP, runs=RUNS,
                      exchanges_per_width=COUNT, widths=WIDTHS, checks_per_build=CASES, blocks=blocks)
        with args.output.open("x") as out:
            json.dump(record, out, indent=2)
            out.write("\n")


if __name__ == "__main__":
    main()
