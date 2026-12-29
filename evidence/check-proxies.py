"""Put altered servers behind the proxies. Each fault must be noticed.

The first build ignores the declared length of a GET, so its content becomes the
next request on a shared connection. The second accepts an upload that stopped
early. It also ends a failed reply as if it had succeeded.

Rattle is built with rustc here, so its altered builds carry no native verdict."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from comparison.proxies import interrupt, run

BUILDS = {
    "C#": ("src/csharp", "csharp", ["dotnet", "build", "-c", "Release", "--disable-build-servers", "--verbosity", "quiet"]),
    "Blood": ("src/blood", "blood", ["blood", "build", "-o", "proxied"]),
}
RUSTC = ["rustc", "--edition=2024", "-A", "warnings", "-O"]
LENGTH = {
    "C#": [("Server.cs", "                var coding = chain.Finish();\n",
            "                var coding = chain.Finish();\n                if (method == \"GET\") length = -1;\n")],
    "Blood": [("server.blood", "            req.chunked = mode == .Chunks\n",
               "            req.chunked = mode == .Chunks\n            if std.bytes.eq(req.request.method.view_of(), b\"GET\") { req.length = 0 }\n")],
    "Rattle": [("src/message.rs", "        size: size.unwrap_or(0),\n",
                "        size: if first == \"GET\" { 0 } else { size.unwrap_or(0) },\n")],
}
ENDINGS = {
    "C#": [("Server.cs", "        if (pos == end) await Fill();\n        return (int)Math.Min(payloadLeft",
            "        if (pos == end) try { await Fill(); } catch (EndOfStreamException) { payloadEnd = []; return 0; }\n        return (int)Math.Min(payloadLeft"),
           ("HttpResponseBody.cs", "            // The head has already reached the transport. Never write a new status.\n",
            "            return;\n#pragma warning disable CS0162\n")],
    "Blood": [("idle.blood", ".Some(.End) => return .Some(400)", ".Some(.End) => return .Some(0)"),
              ("response_stream.blood", "    if !ok || output.failed || short || std.sys.Clock.now()", "    if std.sys.Clock.now()")],
    "Rattle": [("src/request_body.rs", "        let n = bytes.len().min(self.left).min(limit);\n        if n == 0 { return",
                "        let n = bytes.len().min(self.left).min(limit);\n"
                "        if n == 0 { self.left = 0; self.ending = true; self.trailers = Some(Vec::new()); self.failed = false; return Ok(0); }\n"
                "        if false { return"),
               ("src/request_body.rs", "        let n = taken?;\n        if n == 0 { return",
                "        let n = taken?;\n"
                "        if n == 0 { self.left = 0; self.ending = true; self.trailers = Some(Vec::new()); self.failed = false; return Ok(0); }\n"
                "        if false { return"),
               ("src/lib.rs", "if produced.is_err() || self.remaining.unwrap_or(0) != 0 {", "if false {")],
}


def alter(folder, changes):
    for file, old, new in changes:
        text = (folder / file).read_text()
        if text.count(old) != 1:
            raise RuntimeError(f"cannot alter {file}")
        (folder / file).write_text(text.replace(old, new))


def compile_in(folder, *command):
    result = subprocess.run(command, cwd=folder, text=True, capture_output=True, timeout=300)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)


def altered(folder, changes):
    """Copy the libraries with one set of changes and build the programs."""
    commands = {}
    for name, (source, program, build) in BUILDS.items():
        shutil.copytree(ROOT / source, folder / source, ignore=shutil.ignore_patterns("bin", "obj"))
        alter(folder / source, changes[name])
        commands[name] = [part.replace(str(ROOT), str(folder)) for part in run.SERVERS[name]]
    shutil.copytree(ROOT / "comparison/proxies", folder / "comparison/proxies", ignore=shutil.ignore_patterns("bin", "obj", "proxied"))
    shutil.copy(ROOT / "global.json", folder)
    (folder / "workspace.blood").write_text('Workspace { members: ["src/blood", "comparison/proxies/blood"] }\n')
    for source, program, build in BUILDS.values():
        compile_in(folder / "comparison/proxies" / program, *build)
    rattle = folder / "src/rattle"
    for part in ("src", "checks"):
        shutil.copytree(ROOT / "src/rattle" / part, rattle / part)
    alter(rattle, changes["Rattle"])
    compile_in(rattle, *RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib")
    compile_in(rattle, *RUSTC, "--extern", "http11=libhttp11.rlib", "checks/proxied.rs", "-o", "proxied")
    return commands | {"Rattle": [str(rattle / "proxied")]}


missed = []


def caught(rows, name, result, case):
    where = [row for row in rows if row["server"] == name and row["result"] == result and row["case"].startswith(case)]
    if not where:
        missed.append(f"not caught: {name}, {case}")
        return
    proxies = list(dict.fromkeys(row["proxy"] for row in where))
    print(f"caught: {name}, {case}, behind {', '.join(proxies)}: {where[0]['detail']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nginx", default=shutil.which("nginx"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        tools = run.prepare(args.nginx, Path(tmp))
        with ThreadPoolExecutor(2) as pool:
            length, endings = pool.map(altered, (Path(tmp) / "length", Path(tmp) / "endings"), (LENGTH, ENDINGS))
        rows = run.run_all(length, tools)
        for name in length:
            caught(rows, name, "SMUGGLED", "GET with a length")
        rows = interrupt.run_all(endings, tools, together=8, only_endings=True)
        for name in length:
            caught(rows, name, "BROKEN", "client leaves an upload")
            caught(rows, name, "BROKEN", "handler fails, chunked")
    sys.exit("\n".join(missed) or 0)
