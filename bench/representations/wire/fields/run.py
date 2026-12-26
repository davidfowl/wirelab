"""Release library probes in disposable copies. Run after sourcing env.sh."""
from concurrent.futures import ThreadPoolExecutor
import csv
import itertools
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
WORK = ROOT.parent / "scratch/wire/fields/cpu"
LOCK = WORK.parent.parent / "timing.lock"
MODES = ("baseline", "literal", "project")
ENV = dict(os.environ, DOTNET_PROCESSOR_COUNT="1", DOTNET_TieredCompilation="0")


def modify(source, mode):
    if mode == "literal":
        for key in ("Host", "Content-Length"):
            check = f'Ascii.EqualsIgnoreCase(name, "{key.lower()}"u8)'
            assert source.count(check) == 1
            source = source.replace(check, f'name.SequenceEqual("{key}"u8) || {check}')
    if mode == "project":
        old = """            if (key == null && name.ContainsAnyExcept(TokenBytes)) throw new InvalidDataException();
            var match = projection.Match(name);
            selected = match != null;
            key ??= match;
            if (key == null) return ("", "");"""
        assert source.count(old) == 1
        source = source.replace(old, """            var match = projection.Match(name);
            selected = match != null;
            key ??= match;
            if (key == null)
            {
                if (name.ContainsAnyExcept(TokenBytes)) throw new InvalidDataException();
                return ("", "");
            }""")
    return source


def build(mode):
    work = WORK / mode
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "global.json", work)
    (work / "NuGet.Config").write_text("<configuration><packageSources><clear/></packageSources></configuration>")
    src = ROOT / "src/csharp"
    for path in src.glob("*.cs"):
        shutil.copy(path, work)
    (work / "Server.cs").write_text(modify((src / "Server.cs").read_text(), mode))
    project = work / "Http11"
    project.mkdir(exist_ok=True)
    shutil.copy(HERE / "Probe.cs", project)
    shutil.copy(src / "Http11/Http11.csproj", project)
    subprocess.run(["taskset", "-c", "2,3", "dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-p:OutputType=Exe", "-p:RunAnalyzers=false"],
                   env=dict(ENV, DOTNET_TieredCompilation="1"), cwd=project, check=True)
    listing = work / "assembly.txt"
    listing.unlink(missing_ok=True)
    env = dict(ENV, DOTNET_JitDisasm="Wire:*Loop Wire:ProtocolName Wire:Field Http11.HeaderProjection:Match",
               DOTNET_JitStdOutFile=str(listing))
    invoke(mode, 1, env)
    return re.findall(r"^; Assembly listing for method (.+?) \(FullOpts\).*?^; Total bytes of code (\d+)$",
                      listing.read_text(), re.MULTILINE | re.DOTALL)


def invoke(mode, count, env=ENV):
    return subprocess.check_output(["flock", str(LOCK), "taskset", "-c", "4", "dotnet",
                                    "Http11/bin/Release/net11.0/Http11.dll", str(count)],
                                   cwd=WORK / mode, env=env, text=True).splitlines()


def run():
    with ThreadPoolExecutor(max_workers=2) as pool:
        sizes = [(mode, method, size) for mode, results in zip(MODES, pool.map(build, MODES))
                 for method, size in results]
    with (HERE / "codegen.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["variant", "method", "bytes"])
        writer.writerows(sizes)
    with (HERE / "samples.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow("round,order,variant,case,method,count,cpu_ns,elapsed_ns,allocated_bytes,checksum".split(","))
        for i, order in enumerate(itertools.permutations(MODES)):
            for j, mode in enumerate(order):
                for row in csv.reader(invoke(mode, 1 << 21)):
                    writer.writerow([i, j, mode, *row])
            f.flush()


def report():
    with (HERE / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    cases = list(dict.fromkeys((r["method"], r["case"]) for r in rows))
    assert len(cases) == 23 and len(rows) == len(cases) * 18
    print("method case bytes/op", *(f"{mode}(cpu,wall)" for mode in MODES), "paired CPU changes")
    for key in cases:
        group = [r for r in rows if (r["method"], r["case"]) == key]
        (count, allocated, _), = {(int(r["count"]), int(r["allocated_bytes"]), r["checksum"]) for r in group}
        assert [(int(r["round"]), int(r["order"]), r["variant"]) for r in group] == [
            (i, j, mode) for i, order in enumerate(itertools.permutations(MODES)) for j, mode in enumerate(order)]
        assert count == 1 << 21
        output, changes = [], []
        baseline = [int(r["cpu_ns"]) for r in group if r["variant"] == "baseline"]
        for mode in MODES:
            samples = [r for r in group if r["variant"] == mode]
            cpu = sum(int(r["cpu_ns"]) for r in samples) / (count * len(samples))
            wall = median(int(r["elapsed_ns"]) / count for r in samples)
            output.append(f"{cpu:.2f},{wall:.2f}")
            if mode != "baseline":
                ratios = [int(r["cpu_ns"]) / before for r, before in zip(samples, baseline)]
                changes.append(f"{median(ratios) - 1:+.1%} ({sum(x < 1 for x in ratios)}/6 faster)")
        print(*key, allocated / count, *output, *changes)


if __name__ == "__main__":
    if sys.argv[1:] != ["report"]:
        run()
    report()
