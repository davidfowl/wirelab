"""Process-wide managed allocation per closing GET, including the final discard.

One slot serializes all connections. Sample at handler entries 1, 1001, 2001
and 3001. Each interval covers 1,000 responses and drains, plus 1,000 accepts
and request heads ending with the next boundary. Drop the warmup interval.
The last reply is checked outside the counter window. This includes runtime
and application allocations, not just those of the connection worker.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory

from bench.deployment.heap.sustained.run import watcher
from bench.deployment.run import digest
from tests.interop import server
from tests.library.isolation import FINAL, finish
from .build import ARMS

INTERVAL = 1000
ORDER = [(i, arm) for i, order in enumerate((ARMS, ARMS[::-1]), 1) for arm in order]
PROJECT = """<Project Sdk="Microsoft.NET.Sdk">
<PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net11.0</TargetFramework>
<ImplicitUsings>enable</ImplicitUsings><ServerGarbageCollection>true</ServerGarbageCollection>
<NuGetAudit>false</NuGetAudit></PropertyGroup>
<ItemGroup><Reference Include="Http11"><HintPath>Http11.dll</HintPath></Reference></ItemGroup>
</Project>"""
APP = """
using Http11;
if (!System.Runtime.GCSettings.IsServerGC) throw new InvalidOperationException("expected server GC");
var counts = new long[4];
int calls = 0, interval = int.Parse(args[2]);
var body = "abc"u8.ToArray();
await HttpServer.ListenAsync(new ServerOptions { Port = int.Parse(args[0]), MaxConnections = 1 }, (r, _) =>
{
    if (r.Method != "GET" || r.Target != "/") throw new InvalidDataException();
    int call = calls++;
    if (call % interval == 0) counts[call / interval] = GC.GetTotalAllocatedBytes(true);
    if (call == 3 * interval) File.WriteAllText(args[1], string.Join(",", counts));
    return ValueTask.FromResult(new HttpResponse(200, body));
});
"""


def validate(rows, libraries=None):
    if [(r["batch"], r["arm"]) for r in rows] != ORDER:
        raise ValueError("launch order")
    found, costs = {}, {arm: [] for arm in ARMS}
    for r in rows:
        arm, library, samples = r["arm"], r["library"], r["samples"]
        if found.setdefault(arm, library) != library or r["probe"] != rows[0]["probe"]:
            raise ValueError("changed build")
        if (r["watcher"] is not True or r["interval"] != INTERVAL or r["checked"] != INTERVAL * 3 + 1
                or len(samples) != 4
                or not all(type(n) is int and n > 0 for n in samples + r["allocated"])
                or samples[0] >= samples[1]
                or r["allocated"] != [b - a for a, b in zip(samples[1:3], samples[2:])]):
            raise ValueError("allocation interval")
        costs[arm].extend(n / INTERVAL for n in r["allocated"])
    hashes = {*found.values(), rows[0]["probe"]}
    if (len(hashes) != 3 or not all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes)
            or libraries is not None and libraries != found):
        raise ValueError("binary identity")
    return costs


def run(work):
    if not __debug__ or os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or len(os.sched_getaffinity(0)) != 4:
        raise ValueError("use assertions and four CPUs")
    sources = {arm: work / arm / "jit/Http11.dll" for arm in ARMS}
    libraries = {arm: digest(path) for arm, path in sources.items()}
    rows = []
    with TemporaryDirectory() as tmp, (work / "allocated.jsonl").open("x") as out:
        root = Path(tmp)
        (root / "Probe.csproj").write_text(PROJECT)
        (root / "Program.cs").write_text(APP)
        shutil.copyfile(sources["stock"], root / "Http11.dll")
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"], cwd=root, check=True)
        app = root / "bin/Release/net11.0/Probe.dll"
        for batch, arm in ORDER:
            library = app.with_name("Http11.dll")
            shutil.copyfile(sources[arm], library)
            path = root / f"{batch}-{arm}.txt"
            with socket.socket() as reserve:
                reserve.bind(("127.0.0.1", 0))
                address = reserve.getsockname()
            with server(["dotnet", app, str(address[1]), path, str(INTERVAL)], address[1]) as proc:
                for checked in range(1, INTERVAL * 3 + 2):
                    with socket.create_connection(address, 5) as peer, peer.makefile("rb") as reader:
                        peer.sendall(FINAL)
                        finish(reader, b"abc")
                watched = watcher(proc.pid)
            samples = list(map(int, path.read_text().split(",")))
            row = dict(batch=batch, arm=arm, library=digest(library), probe=digest(app), checked=checked,
                       interval=INTERVAL, watcher=watched, samples=samples,
                       allocated=[samples[2] - samples[1], samples[3] - samples[2]])
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
            rows.append(row)
    print(validate(rows, libraries))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    run(parser.parse_args().work.resolve())
