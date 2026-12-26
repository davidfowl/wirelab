"""Bind three Release request-head reads to Lean and exercise each EOF decision."""
import hashlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from verification import eof_path, head_path
from tests.interop import server
from tests.server.head_eof_checks import HEAD, reply

LINE = b"GET /health HTTP/1.1\r\n"
# Mutate one specific source site. The first two deliberately share a literal.
CONTROLS = {
    "idle": ("var line = await RequestLine(true)", "var line = await RequestLine(false)", b"", 400),
    "retry": ("if (line.IsEmpty) line = await RequestLine(true)",
              "if (line.IsEmpty) line = await RequestLine(false)", b"\r\n", 400),
    "fields": ("var raw = await RequestLine(false)", "var raw = await RequestLine(true)", LINE, None),
    "admitted": ("bool committed = false;", "bool committed = used > 1;", LINE, None),
    "branch": ("if (line.IsEmpty) line =", "if (!line.IsEmpty) line =", b"\r\n", 400),
}


def probe(prefix, expected, prior=0):
    with socket.create_connection(("127.0.0.1", 18094), timeout=6) as peer, peer.makefile("rb") as reader:
        peer.sendall(HEAD * prior + prefix)
        peer.shutdown(socket.SHUT_WR)
        for _ in range(prior):
            reply(reader, 200)
        if expected:
            reply(reader, expected)
        if reader.read(1) != b"":
            raise ValueError((prefix, expected, prior))


def live(dll, name):
    with server(["dotnet", str(dll), "serve"], 18094):
        if name in CONTROLS:
            _, _, prefix, expected = CONTROLS[name]
            probe(prefix, expected, 2 if name == "admitted" else 0)
            print(name, "changed loopback outcome to", expected or "silent close")
            return
        count = 0
        for prior in (0, 1, 2):
            # A cut inside the optional CRLF is an incomplete line. A cut
            # exactly after it leaves no bytes of the actual request line.
            for ignored in (b"", b"\r\n"):
                data = ignored + HEAD
                for cut in range(len(data) + 1):
                    expected = None if cut in (0, len(ignored)) else 200 if cut == len(data) else 400
                    probe(data[:cut], expected, prior)
                    count += 1
        print(count, "fresh and pipelined cuts with and without the optional CRLF")


def compile_project(work):
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=work, check=True, timeout=240)
    return work / "bin/Release/net11.0"


def lean(work, module):
    if module not in ("HeadBytes", "EOFBytes"):
        shutil.copy(root / "lean" / f"{module}.lean", work)
    env = dict(os.environ, LEAN_PATH=os.pathsep.join(map(str, (work, work.parent))))
    return subprocess.run(["lean", "-o", f"{module}.olean", f"{module}.lean"], cwd=work,
                          env=env, capture_output=True, text=True, timeout=180)


def require_proof(work, module):
    result = lean(work, module)
    if result.returncode or "sorry" in result.stdout:
        raise ValueError(result.stdout + result.stderr)


def verify(dll, name, tmp):
    work = tmp / (name + dll.stem)
    work.mkdir()
    print(name, dll.name, hashlib.sha256(dll.read_bytes()).hexdigest())
    try:
        head_path.extract(eof_path.INSPECT, dll, work / "HeadBytes.lean")
    except ValueError as error:
        if name != "branch" or str(error) != "unexpected empty-line branch":
            raise
        print("Rejected reversed empty-line branch before Lean")
        return
    if name == "branch":
        raise ValueError("accepted reversed branch")
    eof_path.extract(dll, work / "EOFBytes.lean")
    for module in ("EOFBytes", "HeadBytes", "EOFIL"):
        require_proof(work, module)
    if name == "baseline":
        require_proof(work, "HeadEOF")
        print("Lean checked all three EOF call sites")
        return
    result = lean(work, "HeadEOF")
    if result.returncode != 1 or not any(f"'HeadEOF.{name}'" in line and "sorryAx" in line
                                        for line in result.stdout.splitlines()):
        raise ValueError(result.stdout + result.stderr)
    print("Lean rejected wrong caller at", name)


def run(tmp):
    shutil.copy(root / "global.json", tmp)
    ignore = shutil.ignore_patterns("bin", "obj")
    shutil.copytree(root / "verification/inspect", tmp / "inspect", ignore=ignore)
    eof_path.INSPECT = compile_project(tmp / "inspect") / "Inspect.dll"
    for module in ("LocalIL", "Chunks", "Writes", "ChunkStream"):
        require_proof(tmp, module)
    for name in ("baseline", *CONTROLS):
        work = tmp / name
        shutil.copytree(root / "src/csharp", work, ignore=ignore)
        if name in CONTROLS:
            old, new, _, _ = CONTROLS[name]
            source = work / "Server.cs"
            text = source.read_text()
            if text.count(old) != 1:
                raise ValueError(old)
            source.write_text(text.replace(old, new))
        dll = compile_project(work) / "Direct.dll"
        verify(dll, name, tmp)
        live(dll, name)
        if name == "baseline":
            verify(compile_project(work / "Http11") / "Http11.dll", name, tmp)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder))
