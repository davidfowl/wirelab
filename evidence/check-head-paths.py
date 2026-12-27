"""Prove that a C# handler runs only after a head whose lines all end in CRLF.

Read the Release build of the server, check lean/HeadPaths.lean against it, then
break the source in three ways. Each altered build must fail its own check and
answer 200 to a request that the real build refuses. See evidence/HEAD-PATHS.md.
"""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.interop import server
from verification import head_reads, request_line
from verification.body import INSPECT

PORT = 18094
START = b"GET /health HTTP/1.1\r\nHost: x"
# name: (file, text, altered text, what must reject it, request in separate writes)
CONTROLS = {
    "accept a bare LF": (
        "Wire.cs", "switch (LineTable.Step(b, afterCR))", "switch (b == 10 ? 3 : LineTable.Step(b, afterCR))",
        "The line reader changed", [START + b"\nX: y\r\n\r\n"]),
    "copy unchecked bytes after a CR": (
        "Wire.cs", "case 2: afterCR = 1; stop = 0; break;", "case 2: afterCR = 1; stop = -1; break;",
        "SplitLine.afterCR", [START, b"\ry", b"\n\r\n"]),
    "dispatch before the empty line": (
        "Server.cs", "if (raw.IsEmpty) break;", "if (raw.IsEmpty || count == 2) break;",
        "HeadPaths.checked", [START + b"\r\nA: 1\r\nB: 2\r\n"]),
}
MODULES = ("Policy", "Selector", "StrictLine", "RequestLineSplit", "LineBytes", "StrictLineIL", "SearchBytes",
           "BufferedLine", "RequestLineBytes", "RequestLineIL", "ReadMoreBytes", "SplitLine", "SessionPaths", "HeadPaths")


def script(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "evidence" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


buffered = script("check-buffered-line")


def build(folder):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"], cwd=folder,
                   check=True, stdout=subprocess.DEVNULL, timeout=240)
    return folder / "bin/Release/net11.0"


def tables(dll):
    """The line table and the buffered search. The inspector also exercises the reader."""
    return [json.loads(subprocess.check_output(["dotnet", str(INSPECT), command, str(dll)], timeout=60))
            for command in ("buffered-line", "buffered-body")]


def inputs(dll, work, line):
    work.mkdir()
    head_reads.extract(dll, work)
    buffered.write_inputs(work, *line)
    splitter = request_line.translate(request_line.read(dll, "RequestSeparators"))
    request_line.check_caller(request_line.read(dll, "ParseRequestLine"), head_reads.Body(dll))
    (work / "RequestLineBytes.lean").write_text("namespace RequestLineBytes\n" + "".join(
        f"def {name} : UInt8 := {value}\n" for name, value in zip(("first", "second", "extra"), splitter, strict=True))
        + "end RequestLineBytes\n")


def prove(work):
    """The Lean output, up to and including the first module that fails."""
    log = ""
    for module in MODULES:
        source = ROOT / "lean" / (module + ".lean")
        if not (work / source.name).exists():
            shutil.copy(source, work)
        result = subprocess.run(["lean", "-o", module + ".olean", source.name], cwd=work, stdin=subprocess.DEVNULL,
                                env=dict(os.environ, LEAN_PATH=str(work)), capture_output=True, text=True, timeout=180)
        log += result.stdout + result.stderr
        if result.returncode or "sorryAx" in result.stdout:
            return False, log
    return True, log


def verify(dll, work, line, rejection=None):
    try:
        inputs(dll, work, line)
        passed, log = prove(work)
    except ValueError as error:
        passed, log = False, str(error)
    if rejection is None:
        if not passed:
            raise RuntimeError(log[-3000:])
        return [line for line in log.splitlines() if line.startswith("'HeadPaths.")]
    named = [line for line in log.splitlines() if rejection in line and
             ("sorryAx" in line or line.startswith(rejection))]
    if passed or not named:
        raise RuntimeError(f"{rejection} did not reject the altered build\n{log[-3000:]}")
    return []


def status(writes):
    """Send the parts far enough apart that the server reads them one by one."""
    with socket.create_connection(("127.0.0.1", PORT), timeout=6) as peer:
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for i, part in enumerate(writes):
            if i:
                time.sleep(0.1)
            peer.sendall(part)
        peer.shutdown(socket.SHUT_WR)
        return int(peer.makefile("rb").readline().split()[1])


def run(tmp):
    ignore = shutil.ignore_patterns("bin", "obj")
    shutil.copy(ROOT / "global.json", tmp)
    subprocess.run(["dotnet", "build", "verification/inspect", "-c", "Release", "-v:q"], cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL, timeout=240)
    names = ["baseline", *CONTROLS]
    copies = {name: tmp / str(i) for i, name in enumerate(names)}
    for name, copy in copies.items():
        shutil.copytree(ROOT / "src/csharp", copy, ignore=ignore)
        if name in CONTROLS:
            file, old, new, _, _ = CONTROLS[name]
            text = (copy / file).read_text()
            if text.count(old) != 1:
                raise ValueError(f"No single place to alter for {name}")
            (copy / file).write_text(text.replace(old, new))
    with ThreadPoolExecutor(2) as pool:
        built = dict(zip(copies, pool.map(build, copies.values())))
        # No control changes the tables. The inspector's own reader test refuses
        # the second one, so give Lean the tables of the real build.
        line = tables(built["baseline"] / "Direct.dll")
        proofs = {name: pool.submit(verify, built[name] / "Direct.dll", copies[name] / "lean", line,
                                    CONTROLS[name][3] if name in CONTROLS else None) for name in names}
        # The library that applications use is a separate assembly.
        library = pool.submit(lambda: build(copies["baseline"] / "Http11") / "Http11.dll").result()
        proofs["library"] = pool.submit(verify, library, copies["baseline"] / "library", tables(library))
        for name, proof in proofs.items():
            print(f"Rejected: {name}" if name in CONTROLS else f"Proved: {name}", *proof.result(), sep="\n")
    for name in names:
        with server(["dotnet", str(built[name] / "Direct.dll"), "serve"], PORT):
            if status([START + b"\r\n\r\n"]) != 200:
                raise RuntimeError(f"{name}: refused an ordinary request")
            for control, (*_, writes) in CONTROLS.items():
                found = status(writes)
                if name == "baseline" and found != 400 or name == control and found != 200:
                    raise RuntimeError(f"{name}: {found} for {control}")
    print("The real build refuses all three requests. Each altered build serves its own.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder))
