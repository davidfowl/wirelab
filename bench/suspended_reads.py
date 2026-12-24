"""Isolate .NET server read pooling using the same probe and four temporary library builds."""
import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILDERS = {
    "fill": ("Wire.cs", "async ValueTask Fill()"),
    "line": ("Wire.cs", "async ValueTask<ReadOnlyMemory<byte>> ReadLineBytes(int cap)"),
    "request": ("Server.cs", "async ValueTask<ReadOnlyMemory<byte>> RequestLine(bool first)"),
}
MODES = {"inline": 0, "first": 1, "field": 1, "both": 2}


def unpool(tree, name):
    file, signature = BUILDERS[name]
    path = tree / file
    lines = path.read_text().splitlines(keepends=True)
    index, = (i for i, line in enumerate(lines) if line.strip() == signature)
    if not lines[index-1].strip().startswith("[AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder"):
        raise ValueError(f"Missing pooling attribute on {signature}")
    del lines[index-1]
    path.write_text("".join(lines))


def build(path, output):
    subprocess.run(["dotnet", "build", path, "-c", "Release", "-o", output],
                   stdout=sys.stderr, cwd=ROOT, check=True)


def samples(host):
    raw = subprocess.check_output(["dotnet", host, "--suspended-reads"], cwd=ROOT, timeout=120,
                                  text=True, env=dict(os.environ, DOTNET_TieredCompilation="0"))
    rows = list(csv.DictReader(io.StringIO(raw)))
    if [r["mode"] for r in rows] != list(MODES):
        raise ValueError("Expected the four read schedules in order")
    for row in rows:
        counts = {k: int(v) for k, v in row.items() if k != "mode"}
        n = counts["requests"]
        if (n <= 0 or n != 64 * counts["connections"] or counts["reads"] != 2*n or
                counts["replies"] != n or counts["allocated_bytes"] <= 0 or
                counts["suspensions"] != counts["registrations"] or
                counts["suspensions"] != MODES[row["mode"]]*n):
            raise ValueError(row)
    return rows


def run(work):
    probe = work / "probe"
    build(ROOT / "bench/csharp", probe)
    variants = {"pooled": probe / "Http11.dll"}
    for label in (*BUILDERS, "all"):
        tree = work / label
        shutil.copytree(ROOT / "src/csharp", tree, ignore=shutil.ignore_patterns("bin", "obj"))
        for name in BUILDERS if label == "all" else [label]:
            unpool(tree, name)
        build(tree / "Http11", tree / "out")
        variants[label] = tree / "out/Http11.dll"
    libraries = {k: v.read_bytes() for k, v in variants.items()}
    if len(set(libraries.values())) != len(libraries):
        raise ValueError("Expected a distinct library for each control")
    writer = None
    for trial in range(1, 5):
        for label in libraries if trial % 2 else reversed(libraries):
            binary = libraries[label]
            (probe / "Http11.dll").write_bytes(binary)
            for sample in samples(probe / "AllocationProbe.dll"):
                row = dict(trial=trial, removed=label if label != "pooled" else "none",
                           sha256=hashlib.sha256(binary).hexdigest(), **sample)
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
