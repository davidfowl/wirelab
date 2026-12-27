"""Record one actual early handoff on a separate copy. Never time this DLL."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryFile

from .build import change, compile_project, digest
from .run import LOADS, PORTS, SPARE, pins, run, server, store


def build(root):
    lib = root / "tree/src/csharp"
    path = lib / "SocketWatch.cs"
    before = path.read_text()
    source = change(before, "    static bool Share(int votes)",
                    "    int observed;\n    static bool Share(int votes)")
    source = change(source, "                    pool = true;", """                    long elapsed = Stopwatch.GetTimestamp() - start;
                    if (!pool && served != 0 && share && elapsed <= BatchTicks &&
                        Interlocked.Exchange(ref observed, 1) == 0)
                        Console.Error.WriteLine($"{votes} {batch.Count} {served} {elapsed} {BatchTicks}");
                    pool = true;""")
    dest = root / "observe"
    try:
        path.write_text(source)
        compile_project(lib / "Http11", dest)
    finally:
        path.write_text(before)
    for name in ("Store.dll", "Store.runtimeconfig.json", "Store.deps.json"):
        shutil.copy(root / "vote/control" / name, dest)


def probe(root, client):
    ids = pins(root, client)
    path = root / "observe/Store.dll"
    port = PORTS["C#"]
    if digest(path) != ids["controlStore.dll"]:
        raise ValueError("compute host mismatch")
    args = ["dotnet", str(path), str(port), str(4 + SPARE)]
    with TemporaryFile() as log:
        with server(args, port, stderr=log) as proc:
            store(port, bytes(range(3)))
            rows = run(client, port, proc.pid, False, workload=LOADS["compute"])
        log.seek(0)
        mask, count, served, elapsed, limit = map(int, log.read().split())
    print(json.dumps(dict(mask=mask, batch=count, inline=served, ticks=elapsed, limit=limit,
                          replies=rows["requests"], library=digest(path.with_name("Http11.dll")))))
    if mask.bit_count() < 3 or not 0 < served < count or not 0 <= elapsed <= limit:
        raise ValueError("expected an early handoff")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--probe", type=Path)
    args = parser.parse_args()
    if args.probe:
        probe(args.root.resolve(), args.probe.resolve())
    else:
        build(args.root.resolve())
