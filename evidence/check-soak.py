"""Run the mixed traffic briefly on libraries that leak. Each must be caught.

The clean C# process gets a minute of busy traffic, then two groups
of three periods. Keep the leak fixtures short enough to fit the heap.
Name a server to check only that one. The long run is
`python -m bench.soak.run`."""
from pathlib import Path
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench.soak import run

# A cold .NET process can hold one request past the server's two-second deadlines
# (bench/soak/README.md, "What does a cold C# process do?"). These runs
# check deadlines even during warmup. The long run keeps .NET's defaults.
os.environ["DOTNET_TC_QuickJitForLoops"] = "0"

SOCKET = "using var socket = accepted;"
FIELD = "    static bool Token(char c) =>"
LEAKED = "    static readonly System.Collections.Generic.List<object> Leaked = new();\n" + FIELD
# Only the last three periods retain data. Bound the injected leak so
# a faster loopback cannot exhaust the heap before RSS is scored.
MEMORY = "keep 4 KiB per connection"
RETAIN = """
                if (AppContext.GetData("SoakLeak") is System.Collections.Generic.List<byte[]> retained)
                {
                    lock (retained)
                    {
                        if (retained.Count < 6144)
                        {
                            var block = GC.AllocateArray<byte>(4096, true);
                            block.AsSpan().Fill(1);
                            retained.Add(block);
                        }
                    }
                }"""
# File and its replacements, then the limit each change must miss.
CHANGES = {
    "C#": {
        "lose one byte of each charge": ("src/csharp/RequestBodyBudget.cs", [("Interlocked.Add(ref _available, bytes);", "Interlocked.Add(ref _available, bytes - 1);")],
                                         "budget bytes free"),
        "keep every socket open": ("src/csharp/Server.cs", [(SOCKET, "var socket = accepted; lock (Leaked) Leaked.Add(accepted);"), (FIELD, LEAKED)],
                                   "sockets, first quiet count was"),
        MEMORY: ("src/csharp/Server.cs", [(SOCKET, SOCKET + RETAIN)], "quiet RSS grew"),
    },
    "Blood": {
        "lose one byte of each charge": ("src/blood/application.blood", [("budget.release(charge)", "budget.release(charge - 1)")],
                                         "budget bytes free"),
    },
}
BUILD = {
    "C#": ("bench/soak/csharp", ["dotnet", "build", "-c", "Release", "--disable-build-servers", "--verbosity", "quiet"]),
    "Blood": ("bench/soak/blood", ["blood", "build", "-o", "soak"]),
}


# Observe the same blocking collection as the normal /settle handler, only
# in the temporary probe. Keep the public app and its empty reply unchanged.
COLLECT = "GC.Collect(2, GCCollectionMode.Aggressive, true, true);"
REPORT = """{
        if (request.QueryString == "?retain") AppContext.SetData("SoakLeak", new List<byte[]>());
        int count = 0;
        if (AppContext.GetData("SoakLeak") is List<byte[]> retained)
            lock (retained) count = retained.Count;
        GC.Collect(2, GCCollectionMode.Aggressive, true, true);
        var gc = GC.GetGCMemoryInfo(GCKind.FullBlocking);
        return HttpResponse.Text($"{gc.Index} {gc.HeapSizeBytes - gc.FragmentedBytes} {gc.TotalCommittedBytes} {count}");
    }"""


def short(copy, name, periods=5, *, rss_warm=2, leak=False):
    folder, command = BUILD[name]
    build = subprocess.run(command, cwd=copy / folder, text=True, capture_output=True, timeout=300)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    run.SERVERS[name] = [part.replace(str(ROOT), str(copy)) for part in ORIGINAL[name]]
    heap = []

    def measure(port, pid):
        path = b"/settle?retain" if leak and len(heap) == 3 else b"/settle"
        index, occupied, committed, blocks = map(int, asyncio.run(run.ask(port, path)).split())
        if index <= (heap[-1][0] if heap else 0) or not 0 < occupied <= committed:
            raise RuntimeError("missing or invalid full collection")
        heap.append((index, occupied, committed, blocks))

    rows, missed = run.soak(name, periods, 6, lambda row: None, warm=2, rss_warm=rss_warm,
                            settle=measure if name == "C#" else None)
    if leak:
        counts = [sample[3] for sample in heap]
        print(f"retained 4 KiB blocks: {counts}", flush=True)
        if (len(counts) != 7 or any(counts[:4]) or
                not all(a < b <= 6144 or a == b == 6144 for a, b in zip(counts[3:], counts[4:]))):
            raise RuntimeError("unexpected leak injection")
    if heap:
        print(f"{name}: RSS warmup {rss_warm}, (quiet RSS, occupied, committed) KiB "
              f"{[(r['quiet_kib'], live // 1024, total // 1024) for r, (_, live, total, _) in zip(rows, heap, strict=True)]}",
              flush=True)
    print(f"{name}: peak KiB {[row['peak_kib'] for row in rows]}, planned {rows[0]['ceiling_kib']}", flush=True)
    return missed, [row["quiet_kib"] for row in rows]


ORIGINAL = dict(run.SERVERS)
with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "http11"
    for part in ("src/csharp", "src/blood", "bench/soak/csharp", "bench/soak/blood"):
        shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj", ".blood"))
    # The repository's settings choose the collector, so the copy needs them.
    for part in (*ROOT.glob("Directory.*"), ROOT / "global.json"):
        shutil.copy(part, copy)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "bench/soak/blood"] }\n')
    for name in sys.argv[1:] or CHANGES:
        changes = CHANGES[name]
        if name == "C#":
            probe = copy / "bench/soak/csharp/Program.cs"
            source = probe.read_text()
            if source.count(COLLECT) != 1:
                raise RuntimeError("cannot instrument the soak collection")
            probe.write_text(source.replace(COLLECT, REPORT))
            missed, quiet = short(copy, name, periods=16, rss_warm=10)
        else:
            missed, quiet = short(copy, name)
        if missed:
            raise RuntimeError(f"{name}: {missed}, quiet KiB {quiet}")
        print(f"{name}: every limit held", flush=True)
        for change, (file, edits, limit) in changes.items():
            source = altered = (copy / file).read_text()
            for old, new in edits:
                if altered.count(old) != 1:
                    raise RuntimeError(f"cannot apply: {change}")
                altered = altered.replace(old, new)
            (copy / file).write_text(altered)
            missed, quiet = short(copy, name, 7 if change == MEMORY else 5, leak=change == MEMORY)
            (copy / file).write_text(source)
            if not any(limit in miss for miss in missed):
                raise RuntimeError(f"not caught: {name}, {change}: {missed}, quiet KiB {quiet}")
            print(f"caught: {name}, {change}", flush=True)
