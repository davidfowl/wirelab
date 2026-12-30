"""Run the mixed traffic briefly on libraries that leak. Each must be caught.

Two busy periods warm each build up and three more are compared, six seconds
each. Memory at rest moves by several MiB without a leak, so a suspicion and the
slow leak get nine, compared by bench/soak/level.py. Name a server to check only
that one. The long run is `python -m bench.soak.run`."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench.soak import run
from bench.soak.level import grew

# A cold .NET process can hold one request past the server's two-second deadlines
# (bench/soak/README.md, "What does a cold C# process do?"). These runs are too
# short to warm up, and they look for leaks. The long run keeps .NET's defaults.
os.environ["DOTNET_TC_QuickJitForLoops"] = "0"

SOCKET = "using var socket = accepted;"
FIELD = "    static bool Token(char c) =>"
LEAKED = "    static readonly System.Collections.Generic.List<object> Leaked = new();\n" + FIELD
# File and its replacements, then the limit each change must miss.
CHANGES = {
    "C#": {
        "lose one byte of each charge": ("src/csharp/RequestBodyBudget.cs", [("Interlocked.Add(ref _available, bytes);", "Interlocked.Add(ref _available, bytes - 1);")],
                                         "budget bytes free"),
        "keep every socket open": ("src/csharp/Server.cs", [(SOCKET, "var socket = accepted; lock (Leaked) Leaked.Add(accepted);"), (FIELD, LEAKED)],
                                   "sockets, first quiet count was"),
        "keep 4 KiB per connection": ("src/csharp/Server.cs", [(SOCKET, SOCKET + " lock (Leaked) Leaked.Add(GC.AllocateArray<byte>(4096, true));"), (FIELD, LEAKED)],
                                       "quiet RSS grew"),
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


WARM = 2
# Periods of a run whose memory at rest is in question.
LONGER = 11
SLOW = "keep 4 KiB per connection"


def short(copy, name, periods=5):
    folder, command = BUILD[name]
    build = subprocess.run(command, cwd=copy / folder, text=True, capture_output=True, timeout=300)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    run.SERVERS[name] = [part.replace(str(ROOT), str(copy)) for part in ORIGINAL[name]]
    rows, missed = run.soak(name, periods, 6, lambda row: None, warm=WARM)
    print(f"{name}: peak KiB {[row['peak_kib'] for row in rows]}, planned {rows[0]['ceiling_kib']}", flush=True)
    quiet = [row["quiet_kib"] for row in rows]
    if periods == LONGER:
        missed = [miss for miss in missed if not miss.startswith("quiet RSS grew")]
        if grew(quiet[WARM:]):
            missed.append(f"quiet RSS grew: {quiet}")
    return missed, quiet


ORIGINAL = dict(run.SERVERS)
with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "http11"
    for part in ("src/csharp", "src/blood", "bench/soak"):
        shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj"))
    # The repository's settings choose the collector, so the copy needs them.
    for part in (*ROOT.glob("Directory.*"), ROOT / "global.json"):
        shutil.copy(part, copy)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "bench/soak/blood"] }\n')
    for name in sys.argv[1:] or CHANGES:
        changes = CHANGES[name]
        missed, quiet = short(copy, name)
        # Three readings cannot tell a jump of a few MiB from a leak. Look again
        # for longer.
        if missed and all(miss.startswith("quiet RSS grew") for miss in missed):
            print(f"{name}: {missed}, quiet KiB {quiet}. Looking again", flush=True)
            missed, quiet = short(copy, name, LONGER)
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
            missed, quiet = short(copy, name, LONGER if change == SLOW else 5)
            (copy / file).write_text(source)
            if not any(limit in miss for miss in missed):
                raise RuntimeError(f"not caught: {name}, {change}: {missed}, quiet KiB {quiet}")
            print(f"caught: {name}, {change}", flush=True)
