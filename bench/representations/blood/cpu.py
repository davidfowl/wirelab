"""Compare CPU for the same native workloads in alternating subprocesses on Linux."""
import argparse
import json
from pathlib import Path
import resource
from statistics import median
import subprocess
import tempfile

from run import CHECKS, HERE, prepare

ITERATIONS = {"get": 300000, "pipeline": 60000, "fields": 40000, "reply": 60000}


def build(root, work):
    work.mkdir()
    prepare(root, work)
    # Keep all shared implementation files. Replace only the CLI entry
    # point and run the same inner loops with fixed counts per process.
    (work / "main.blood").unlink()
    probe = work / "probe.blood"
    code = probe.read_text().replace("mut b: std.perf.Bencher", "iterations: u64")
    code = code.replace("while b.step()", "for _iteration in 0..iterations")
    code += """
pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host } {
        let args = std.os.args()
        if args.len() != 1 { return 1 }
"""
    for name, n in ITERATIONS.items():
        code += f'        if args[0] == "{name}" && bench_{name}({n}) == {CHECKS[name]} {{ return 0 }}\n'
    probe.write_text(code + "        1\n    }\n}\n")
    subprocess.run(["blood", "build", "-o", "timed"], cwd=work, check=True)
    return work / "timed"


def cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def measure(programs):
    for name, count in ITERATIONS.items():
        observations = {key: [] for key in programs}
        for trial in range(8):
            order = list(programs)
            if trial % 2:
                order.reverse()
            for key in order:
                start = cpu()
                subprocess.run([programs[key], name], timeout=30, check=True)
                observations[key].append(round((cpu() - start) * 1e9))
        print(name, "median process CPU ns per operation",
              {k: round(median(v) / count, 1) for k, v in observations.items()}, flush=True)
        yield dict(name=name, iterations=count, cpu_ns=observations)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", type=Path, default=HERE.parents[2])
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        binaries = {key: build(getattr(args, key), Path(folder) / key) for key in ("baseline", "candidate")}
        rows = list(measure(binaries))
    with args.output.open("x") as out:
        print(json.dumps(rows, separators=(",", ":")), file=out)
