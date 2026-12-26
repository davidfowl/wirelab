"""Interleave short runs of three independent clients inside one .NET process."""
import argparse
import csv
from itertools import permutations
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.library import process_clock
from .build import ROOT, HERE
from .run import REPEAT, clients, line, origin

COUNT = 4096
ORDERS = tuple(permutations(REPEAT))
COLUMNS = ("process", "round", "order", "client", "n", "cpu_ns")


def build(root):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("Directory.Build.props", "global.json"):
            shutil.copyfile(ROOT / name, work / name)
        src = ROOT / "bench/clients/csharp"
        project = (src / "Clients.csproj").read_text().split("<ItemGroup>")[0]
        body = (src / "Program.cs").read_text()
        start = body.index("    var socket =")
        end = body.index("\n}\nelse\n", start)
        loop = """using System.Net.Sockets;
using Http11;
public static class Loop
{
    public static async Task<Func<int, Task>> Open(string port)
    {
    if (System.Runtime.Loader.AssemblyLoadContext.GetLoadContext(typeof(ClientConnection).Assembly) !=
        System.Runtime.Loader.AssemblyLoadContext.GetLoadContext(typeof(Loop).Assembly))
        throw new InvalidOperationException("Unexpected library context");
    const string name = "small", path = "/small";
    int size = 13;
    bool post = false;
    byte[] body = "hello, origin"u8.ToArray();
    Func<int, Task> run;
""" + body[start:end] + "\n    return run;\n" + body[body.index("void Check("):] + "\n    }\n}\n"
        for name in ("Loop", "Shared"):
            dest = work / name
            dest.mkdir()
            if name == "Loop":
                shutil.copyfile(root / "plain/before/Http11.dll", dest / "Http11.dll")
                xml = project.replace("<OutputType>Exe</OutputType>", "") + (
                    '<ItemGroup><Reference Include="Http11"><HintPath>Http11.dll</HintPath>'
                    '</Reference></ItemGroup></Project>')
                (dest / "Loop.cs").write_text(loop)
            else:
                xml = project + "</Project>"
                shutil.copyfile(HERE / "Shared.cs", dest / "Shared.cs")
            (dest / (name + ".csproj")).write_text(xml)
            subprocess.run(["dotnet", "build", "-c", "Release", "-o", root / name,
                            "-p:UseSharedCompilation=false"], cwd=dest, check=True, stdout=sys.stderr)
        shutil.copyfile(root / "Loop/Loop.dll", root / "Shared/Loop.dll")


def run(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(COLUMNS)
    clients.CORES = clients.CORES[-2:] + clients.CORES[-3:-2]
    with origin() as (_, port):
        for idx in range(3):
            names = REPEAT[idx:] + REPEAT[:idx]
            paths = [root / "plain" / ("before" if name == "copy" else name) / "Http11.dll" for name in names]
            cmd = ["dotnet", str(root / "Shared/Shared.dll"), port, *map(str, paths)]
            with clients.start(cmd, clients.CORES[:2]) as proc:
                try:
                    if line(proc) != "ready":
                        raise RuntimeError("failed to open clients")
                    clock = process_clock(proc.pid)

                    def drive(name, n):
                        start = clock()
                        proc.stdin.write(f"{names.index(name)} {n}\n")
                        proc.stdin.flush()
                        if line(proc) != "ready":
                            raise RuntimeError("client exchange failed")
                        return round((clock() - start) / n, 1)

                    for name in names:
                        drive(name, clients.WARM)
                    for i, order in enumerate(ORDERS * 2):
                        for j, name in enumerate(order):
                            writer.writerow([idx, i, j, name, COUNT, drive(name, COUNT)])
                            sys.stdout.flush()
                    proc.stdin.write("stop\n")
                    proc.stdin.close()
                    if proc.wait(10):
                        raise RuntimeError("shared process failed")
                finally:
                    proc.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["build", "run"])
    args = parser.parse_args()
    if not __debug__ or len(clients.CORES) < 3:
        parser.error("enable assertions and use at least three CPUs")
    (build if args.mode == "build" else run)(args.root.resolve())
