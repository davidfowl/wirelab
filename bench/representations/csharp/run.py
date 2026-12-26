"""Measure the public library with the same hosted peer before and after."""
import argparse
import csv
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "d3f4dc56fa21f3cae1cc190a26593b74fc270428"
PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net11.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <OutputType>Exe</OutputType>
    <Nullable>enable</Nullable>
    <NuGetAudit>false</NuGetAudit>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="../src/csharp/Http11/Http11.csproj" />
  </ItemGroup>
</Project>"""


def build(dest, baseline):
    def copy(path):
        target = dest / path
        target.parent.mkdir(exist_ok=True, parents=True)
        if baseline:
            target.write_bytes(subprocess.check_output(
                ["git", "show", f"{BASE}:{path}"], cwd=ROOT))
        else:
            shutil.copy(ROOT / path, target)
        return target

    copy("global.json")
    project = copy("src/csharp/Http11/Http11.csproj")
    for group in ElementTree.parse(project).iter("Compile"):
        for name in group.attrib["Include"].split(";"):
            if Path(name).parent != Path("..") or Path(name).suffix != ".cs":
                raise ValueError("Unexpected library source")
            copy("src/csharp/" + Path(name).name)
    app = dest / "peer"
    app.mkdir()
    (app / "Peer.csproj").write_text(PROJECT)
    shutil.copy(HERE / "Probe.cs.in", app / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True)
    return app / "bin/Release/net11.0/Peer.dll"


def run(cpu, focus):
    with tempfile.TemporaryDirectory() as tmp:
        apps = {key: build(Path(tmp) / key, key == "before") for key in ("before", "after")}
        samples = {}
        timings = []
        for pair in range(8 if cpu else 2):
            for key in (reversed(apps) if pair % 2 else apps):
                cmd = ["dotnet", apps[key]]
                if focus:
                    cmd.extend(["--focus", str(pair)])
                elif cpu:
                    cmd.append("--cpu")
                raw = subprocess.check_output(cmd, text=True, timeout=180,
                                              env=dict(os.environ, DOTNET_TieredCompilation="0",
                                                       DOTNET_PROCESSOR_COUNT="2"))
                rows = list(csv.reader(io.StringIO(raw)))[1:]
                if focus:
                    rows.sort()
                stable = [row[:-1] for row in rows]
                if len(rows) != (3 if focus else 8 if cpu else 44) or stable != samples.setdefault(key, stable):
                    raise ValueError(f"Incomplete or unstable {key} sample")
                for batch, case, *_, ns in rows:
                    timings.append((pair, key, batch, case, ns))
        result = []
        for a, b in zip(samples["before"], samples["after"], strict=True):
            if a[:2] != b[:2] or a[3:] != b[3:]:
                raise ValueError(f"Output changed for {a[:2]}")
            result.append((*a[:2], a[2], b[2], float(a[2]) - float(b[2])))
        if cpu:
            print("pair,build,requests,case,cpu_ns")
        else:
            print("requests,case,before_bytes,after_bytes,saved_bytes")
        for row in timings if cpu else result:
            print(*row, sep=",")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--focus", action="store_true")
    args = parser.parse_args()
    run(args.cpu or args.focus, args.focus)
