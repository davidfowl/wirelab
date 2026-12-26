"""Check the small response in memory, with CPU and allocation counts on a fixed path."""
import argparse
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.library import process_clock
from .build import HERE, ROOT, replace_one

BUILDS = ("before", "both", "copy")
CASES = (("Content-Type", "fixed"), ("Content-Type", "chunked"), ("Content-TypX", "fixed"))
COUNT = 65536


def build(root):
    with TemporaryDirectory() as tmp:
        source = Path(tmp)
        for name in ("Directory.Build.props", "global.json"):
            shutil.copyfile(ROOT / name, source / name)
        scaffold = (ROOT / "bench/csharp/Exchange.cs").read_text()
        marker = "abstract class ProbeStream : Stream"
        if scaffold.count(marker) != 1:
            raise ValueError("probe stream changed")
        (source / "Stream.cs").write_text("using System.Buffers.Text;\n" + scaffold[scaffold.index(marker):])
        shutil.copyfile(HERE / "Exchange.cs", source / "Exchange.cs")
        template = (ROOT / "bench/clients/csharp/Clients.csproj").read_text()
        project = replace_one(template, '<ProjectReference Include="../../../src/csharp/Http11/Http11.csproj" />',
                              '<Reference Include="Http11"><HintPath>Http11.dll</HintPath></Reference>')
        (source / "Meter.csproj").write_text(project)
        shutil.copyfile(root / "plain/before/Http11.dll", source / "Http11.dll")
        subprocess.run(["dotnet", "build", "-c", "Release", "-o", root / "local/before",
                        "-p:UseSharedCompilation=false"], cwd=source, stdout=sys.stderr, check=True)
    shutil.copytree(root / "local/before", root / "local/both", dirs_exist_ok=True)
    shutil.copyfile(root / "plain/both/Http11.dll", root / "local/both/Http11.dll")


def sample(root, name, field, framing, listing=None):
    env = dict(os.environ, DOTNET_TieredCompilation="0")
    if listing:
        env.update(DOTNET_JitDisasm="Wire:* *MoveNext*", DOTNET_JitStdOutFile=str(listing))
    variant = "before" if name == "copy" else name
    cmd = ["dotnet", root / "local" / variant / "Meter.dll", field, framing]
    with subprocess.Popen(cmd, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            if proc.stdout.readline().strip() != "ready":
                raise RuntimeError("synchronous response check failed")
            cpu = process_clock(proc.pid)
            start = cpu()
            proc.stdin.write("\n")
            proc.stdin.flush()
            value = proc.stdout.readline()
            cost = cpu() - start
            proc.stdin.write("\n")
            proc.stdin.close()
            if proc.wait(10) or cost <= 0 or int(value) <= 0:
                raise RuntimeError("incomplete exchange sample")
            return round(cost / COUNT, 1), round(int(value) / COUNT, 3)
        finally:
            proc.kill()


def collect(root):
    from itertools import permutations
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "order", "field", "framing", "build", "n", "cpu_ns", "bytes"])
    for i, builds in enumerate(permutations(BUILDS)):
        for field, framing in CASES:
            for j, name in enumerate(builds):
                writer.writerow([i, j, field, framing, name, COUNT, *sample(root, name, field, framing)])
                sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["build", "collect"])
    args = parser.parse_args()
    (build if args.mode == "build" else collect)(args.root.resolve())
