"""Observe who publishes and who attempts accept. Preserve the first drain verdict."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from tests.server.admission.probe import instrument
from .check import ARMS, prepare
from ..variant import BROADCAST

HERE = Path(__file__).parent
# Each modified library is compiled once. Reuse it in fresh processes.
CASES = {"stored": ("stored",), "captured": ("captured", "omit"),
         "detached": ("detached", "held")}
SEEDS = (0, 1, 2, 3)


def build(work, arm):
    app = prepare(work, arm)
    shutil.copy(HERE / "Context.cs.in", app / "LaunchLog.cs")
    instrument(app.parent / "Server.cs", [
        ("var slot = idle.Add(index);", 'var slot = idle.Add(index); LaunchLog.Mark("register", index);'),
        ("pool = Task.WhenAll(slots);", 'pool = Task.WhenAll(slots); LaunchLog.Mark("aggregate");'),
        (BROADCAST, '''LaunchLog.Broadcast();
        ready.SetResult(LaunchLog.Mode != "omit");
        LaunchLog.Published();'''),
    ])
    instrument(app / "ListenerTransport.cs", [
        ("        Attempts++;", '        LaunchLog.Mark("attempt", index); Attempts++;'),
    ])
    schedules = app / "ListenerSchedules.cs"
    source = schedules.read_text()
    start = source.index("        Step(() =>\n        {\n            if (borrowed)")
    assertion = 'Require(server.Attempts == slots, "wrong accept capacity");'
    end = source.index(assertion, start) + len(assertion)
    block = source[start:end]
    instrument(schedules, [
        (block, """        LaunchLog.Queue = context;
        LaunchLog.Thread = Environment.CurrentManagedThreadId;
        try
        {
""" + block + """
        }
        finally { LaunchLog.Finish(server, random, slots); }
        if (LaunchLog.Mode.Length > 0) return;"""),
        ("int count = int.Parse(args[0]);", """LaunchLog.Mode = args[1];
        int count = int.Parse(args[0]);"""),
        ("for (int seed = 0; seed < count; seed++) Run(seed, totals);",
         "Run(count, totals); if (LaunchLog.Mode.Length > 0) return 0;"),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:OutputType=Exe", "-p:ImplicitUsings=enable", "-v:q"],
                   cwd=app, check=True, stdout=sys.stderr, timeout=180)
    binary = app / "bin/Release/net11.0/Http11.dll"
    config = json.loads(binary.with_suffix(".runtimeconfig.json").read_text())
    if config["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("expected server GC")
    return binary


def capture(reverse):
    for arm in ARMS[::-1] if reverse else ARMS:
        with TemporaryDirectory() as tmp:
            binary = build(Path(tmp), arm)
            digest = sha256(binary.read_bytes()).hexdigest()
            for mode in CASES[arm]:
                for seed in SEEDS[::-1] if reverse else SEEDS:
                    result = subprocess.run(["dotnet", binary, str(seed), mode],
                                            text=True, capture_output=True, timeout=30)
                    if result.returncode and (result.returncode != 1 or
                                              "wrong accept capacity" not in result.stderr):
                        raise RuntimeError(result.stderr)
                    row = json.loads(result.stdout)
                    print(json.dumps(dict(arm=arm, mode=mode, seed=seed, sha256=digest,
                                          status=result.returncode, **row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reverse", action="store_true")
    capture(parser.parse_args().reverse)
