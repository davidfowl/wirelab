"""Build matched native probes or explicitly select Rust compatibility mode."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CASES = ("one", "sixteen", "GET", "HEAD", "POST")


def build(source, folder, before, compat, allocations=False, select_case=False):
    shutil.copytree(source, folder, ignore=shutil.ignore_patterns("bazel-*"))
    code = (HERE / "probe.rs").read_text()
    if before:
        code = code.replace("Response::static_text", "Response::text")
    if select_case:
        marker = "    for _ in 0..128 { action(); }"
        if code.count(marker) != 1:
            raise ValueError("expected one warmup loop")
        code = code.replace(marker, '    if std::env::args().nth(2).unwrap() != name { return; }\n' + marker)
    if allocations:
        if not compat:
            raise ValueError("allocation instrumentation is Rust compatibility only")
        code = code.replace("use std::time::{Duration, Instant};", "use std::time::Duration;")
        code = code.replace("let start = Instant::now();", "let start = snapshot();")
        code = code.replace('println!("{name} {count} {}", start.elapsed().as_nanos());', """
    let end = snapshot();
    println!("{name} {count} {} {} {}", end.0-start.0, end.1-start.1, end.2-start.2);""")
        code += (HERE / "alloc.rs").read_text()
    (folder / "probe.rs").write_text(code)
    if compat:
        cmd = ["rustc", "--edition=2024", "-A", "dead_code", "-O"]
        subprocess.run(cmd + ["--crate-name", "http11", "--crate-type", "rlib", "src/lib.rs"],
                       cwd=folder, check=True)
        subprocess.run(cmd + ["--extern", "http11=libhttp11.rlib", "probe.rs"], cwd=folder, check=True)
        return folder / "probe"
    compiler = HERE.parents[3] / ".tools/rattle/rattle"
    if not (compiler / "build/rattle").is_file():
        raise FileNotFoundError("bootstrap the native compiler first")
    module = folder / "MODULE.bazel"
    module.write_text(module.read_text().replace("../../../.tools/rattle/rattle", str(compiler)))
    with (folder / "BUILD.bazel").open("a") as out:
        out.write('''
rattle_binary(
    name = "probe",
    proved = True,
    proofs = [],
    root = "probe.rs",
    srcs = ["probe.rs"],
    deps = ["@rattle//library/std", ":http11"],
)
''')
    subprocess.run(["bazel", "--output_user_root=" + os.environ["XDG_CACHE_HOME"] + "/bazel",
                    "--batch", "build", ":probe"], cwd=folder, check=True)
    binary = folder / "bazel-bin/probe"
    if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
        raise ValueError("native verdict mismatch")
    return binary


def allocations(args):
    with tempfile.TemporaryDirectory() as tmp, args.csv.open("x") as out:
        rows = csv.writer(out, lineterminator="\n")
        rows.writerow(["mode", "arm", "sha256", "case", "count", "alloc", "realloc", "requested_bytes"])
        for arm, src in (("before", args.before), ("after", args.after)):
            exe = build(src, Path(tmp) / arm, arm == "before", True, allocations=True)
            digest = hashlib.sha256(exe.read_bytes()).hexdigest()
            data = subprocess.check_output([exe, str(args.count)], text=True, timeout=180)
            for case, line in zip(CASES, data.splitlines(), strict=True):
                key, count, *totals = line.split()
                numbers = list(map(int, totals))
                if key != case or int(count) != args.count or len(numbers) != 3 or min(numbers) < 0:
                    raise ValueError(line)
                rows.writerow(["rustc-compat", arm, digest, key, count, *numbers])
                print(arm, key, *(n / args.count for n in numbers))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path, help="baseline src/rattle directory")
    cli.add_argument("after", type=Path, help="candidate src/rattle directory")
    cli.add_argument("csv", type=Path)
    cli.add_argument("--compat", action="store_true")
    cli.add_argument("--allocations", action="store_true", help="separate Rust allocator measurement")
    cli.add_argument("--count", type=int, default=4096)
    cli.add_argument("--pairs", type=int, default=8)
    args = cli.parse_args()
    if args.count < 1 or args.pairs < 2 or args.pairs % 2:
        cli.error("positive count and even pair count required")
    if args.allocations:
        if not args.compat:
            cli.error("--allocations requires --compat")
        print("rustc-compat allocations, reallocations, requested bytes per batch")
        return allocations(args)
    mode = "rustc-compat" if args.compat else "native"
    print(mode, flush=True)
    samples = {name: [] for name in CASES}
    with tempfile.TemporaryDirectory() as tmp:
        builds = []
        for label, src in (("before", args.before), ("after", args.after)):
            exe = build(src, Path(tmp) / label, label == "before", args.compat)
            builds.append((label, exe, hashlib.sha256(exe.read_bytes()).hexdigest()))
        with args.csv.open("x") as out:
            rows = csv.writer(out, lineterminator="\n")
            rows.writerow(["mode", "pair", "arm", "sha256", "case", "count", "ns"])
            for i in range(args.pairs):
                times = {}
                for arm, path, digest in builds:
                    data = subprocess.check_output([path, str(args.count)], text=True, timeout=180)
                    for case, line in zip(CASES, data.splitlines(), strict=True):
                        key, count, elapsed = line.split()
                        if key != case or int(count) != args.count or int(elapsed) <= 0:
                            raise ValueError(line)
                        times[case, arm] = int(elapsed) / args.count
                        rows.writerow([mode, i, arm, digest, key, count, elapsed])
                builds.reverse()
                for case in CASES:
                    samples[case].append((times[case, "before"], times[case, "after"]))
    print("case median-before-ns median-after-ns median-paired-change-ns faster-pairs")
    for case, values in samples.items():
        print(case, *(round(median(v), 1) for v in zip(*values)),
              round(median(b - a for a, b in values), 1), sum(b < a for a, b in values))


if __name__ == "__main__":
    main()
