"""Run one-variable comparisons of the C# streaming server's suspended read."""
import csv
import hashlib
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
BENCH = Path("bench/csharp")
SERVER = Path("src/csharp")
BUILDER = "    [AsyncMethodBuilder(typeof(PoolingAsyncValueTaskMethodBuilder<>))]\n"
FIELDS = ["tiering", "group", "position", "build", "trial", "waits", "requests",
          "allocated_bytes", "cpu_ticks", "wall_ticks"]


def build(root, name):
    project = root / BENCH
    project.mkdir(parents=True)
    shutil.copy(ROOT / "global.json", root)
    for pattern in ("*.cs", "*.csproj"):
        for path in (ROOT / BENCH).glob(pattern):
            shutil.copy(path, project)
    shutil.copytree(ROOT / SERVER, root / SERVER, ignore=shutil.ignore_patterns("bin", "obj"))
    path = root / SERVER / "HttpRequestBody.cs"
    text = path.read_text()
    if text.count(BUILDER) != 1 or BUILDER + "    async ValueTask<int> ConsumeAsync" not in text:
        raise ValueError("Expected just one builder on ConsumeAsync")
    if name == "default":
        path.write_text(text.replace(BUILDER, ""))
    subprocess.run(["dotnet", "build", str(BENCH), "-c", "Release", "-v:q", "--disable-build-servers"],
                   cwd=root, check=True, stdout=sys.stderr, timeout=180)
    folder = project / "bin/Release/net11.0"
    print(name, "Http11.dll", hashlib.sha256((folder / "Http11.dll").read_bytes()).hexdigest(),
          file=sys.stderr)
    return folder / "AllocationProbe.dll"


def compare(work):
    programs = {name: build(work / name, name) for name in ("default", "pooled")}
    for tiering in ("default", "off"):
        env = os.environ.copy()
        for key in ("DOTNET_TieredCompilation", "COMPlus_TieredCompilation"):
            env.pop(key, None)
        if tiering == "off":
            env["DOTNET_TieredCompilation"] = "0"
        for group, order in enumerate(("ABBA", "BAAB", "ABBA", "BAAB"), 1):
            for position, code in enumerate(order, 1):
                name = "default" if code == "A" else "pooled"
                result = subprocess.check_output(["dotnet", programs[name], "--upload-reads"],
                                                 env=env, text=True, timeout=120)
                rows = list(csv.DictReader(result.splitlines()))
                if [(int(r["waits"]), int(r["trial"])) for r in rows] != [
                        (n, t) for n in (0, 1, 8) for t in range(1, 6)]:
                    raise ValueError("Incomplete upload run")
                for row in rows:
                    yield dict(tiering=tiering, group=group, position=position, build=name, **row)


def report(rows):
    for tier in ("default", "off"):
        for waits in (0, 1, 8):
            subset = [r for r in rows if r["tiering"] == tier and int(r["waits"]) == waits]
            for name in ("default", "pooled"):
                runs = [r for r in subset if r["build"] == name]
                if len(runs) != 40:
                    raise ValueError("Expected eight processes with five samples each")
                byte_counts = [int(r["allocated_bytes"]) / int(r["requests"]) for r in runs]
                cpu = [int(r["cpu_ticks"]) / 10 / int(r["requests"]) for r in runs]
                print(tier, waits, name, "bytes median/min/max",
                      *(round(x, 2) for x in (statistics.median(byte_counts), min(byte_counts), max(byte_counts))),
                      "median process CPU us", round(statistics.median(cpu), 2), file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        with open(sys.argv[1], newline="") as source:
            report(list(csv.DictReader(source)))
    else:
        with tempfile.TemporaryDirectory() as folder:
            rows = list(compare(Path(folder)))
        report(rows)
        writer = csv.DictWriter(sys.stdout, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
