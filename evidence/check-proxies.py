"""Put altered servers behind the proxies. The hidden request must be noticed.

Each altered build ignores the declared length of a GET. The proxy forwards the
content, and the server reads it as the next request on a shared connection."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from comparison.proxies import run

CHANGES = {
    "C#": ("src/csharp", "Server.cs", "                var coding = chain.Finish();\n",
           "                var coding = chain.Finish();\n                if (method == \"GET\") length = -1;\n",
           "csharp", ["dotnet", "build", "-c", "Release", "--disable-build-servers", "--verbosity", "quiet"]),
    "Blood": ("src/blood", "server.blood", "            req.chunked = mode == .Chunks\n",
              "            req.chunked = mode == .Chunks\n            if std.bytes.eq(req.request.method.view_of(), b\"GET\") { req.length = 0 }\n",
              "blood", ["blood", "build", "-o", "proxied"]),
}
parser = argparse.ArgumentParser()
parser.add_argument("--nginx", default=shutil.which("nginx"))
args = parser.parse_args()

with tempfile.TemporaryDirectory() as tmp:
    copy, commands = Path(tmp) / "http11", {}
    for source, file, old, new, program, build in CHANGES.values():
        shutil.copytree(ROOT / source, copy / source, ignore=shutil.ignore_patterns("bin", "obj"))
        text = (copy / source / file).read_text()
        if text.count(old) != 1:
            raise RuntimeError(f"cannot alter {file}")
        (copy / source / file).write_text(text.replace(old, new))
    shutil.copytree(ROOT / "comparison/proxies", copy / "comparison/proxies", ignore=shutil.ignore_patterns("bin", "obj", "proxied"))
    shutil.copy(ROOT / "global.json", copy)
    (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "comparison/proxies/blood"] }\n')
    for name, (*_, program, build) in CHANGES.items():
        result = subprocess.run(build, cwd=copy / "comparison/proxies" / program, text=True, capture_output=True, timeout=300)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        commands[name] = [part.replace(str(ROOT), str(copy)) for part in run.SERVERS[name]]
    rows = run.run_all(commands, run.prepare(args.nginx, Path(tmp)))
    for name in CHANGES:
        caught = {row["proxy"]: row["detail"] for row in rows if row["server"] == name and row["result"] == "SMUGGLED" and row["case"] == "GET with a length"}
        others = sorted({row["case"] for row in rows if row["server"] == name and row["result"] in ("SMUGGLED", "PROBE")} - {"GET with a length"})
        if not caught:
            raise RuntimeError(f"not caught: {name}")
        print(f"caught: {name} behind {', '.join(caught)}: handler saw {next(iter(caught.values()))}. Other cases affected: {others or 'none'}", flush=True)
