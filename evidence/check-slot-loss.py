"""Run C# connections out of memory many times over. Every slot must survive.

The server has four slots and a heap too small for four uploads of 4 MiB. The
upload body is inside the body budget, so admission lets it in."""
from pathlib import Path
import os
import shutil
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SERVER = "src/csharp/Server.cs"
SLOTS, SIZE, HEAP = 4, 4 << 20, 12 << 20
CHANGES = {
    "let an error end its slot": ("try { await Serve(accepted); }\n                catch (Exception ex)",
                                  "try { await Serve(accepted); }\n                catch (Exception ex) when (ex is IOException)", "slots answered"),
    "trust the reporter": ("try { settings.ConnectionError?.Invoke(ex); }\n                    catch (Exception) { }",
                           "settings.ConnectionError?.Invoke(ex);", "slots answered"),
}


def ask(peer, target=b"/"):
    peer.sendall(b"GET %s HTTP/1.1\r\nHost: a\r\n\r\n" % target)
    data = b""
    while b"\r\n\r\n" not in data or not data.partition(b"\r\n\r\n")[2]:
        if not (part := peer.recv(4096)):
            raise ConnectionError(f"closed after {data}")
        data += part
    if not data.startswith(b"HTTP/1.1 200"):
        raise ConnectionError(repr(data[:40]))
    return int(data.partition(b"\r\n\r\n")[2])


def connect(port, wait):
    peer = socket.create_connection(("127.0.0.1", port), wait)
    peer.settimeout(wait)
    return peer


# Hold every connection open, so each answer needs a slot of its own.
def answering(port):
    peers, answers = [], 0
    try:
        for _ in range(SLOTS):
            peers.append(connect(port, 5))
            ask(peers[-1])
            answers += 1
    except OSError:
        pass
    finally:
        for peer in peers:
            peer.close()
    return answers


def burst(port):
    peers = []
    for _ in range(SLOTS):
        try:
            peers.append(connect(port, 5))
            peers[-1].sendall(b"POST / HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n\r\n" % SIZE + b"a" * (SIZE - 1))
        except OSError:
            pass
    for peer in peers:
        try:
            peer.sendall(b"a")
            peer.recv(4096)
        except OSError:
            pass
        peer.close()


def run(work):
    build = subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "--disable-build-servers",
                            "--verbosity", "quiet"], cwd=work, timeout=180, capture_output=True, text=True)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    server = subprocess.Popen(["dotnet", work / "tests/library/csharp/bin/Release/net11.0/Checks.dll", "slots", str(port), str(SLOTS)],
                              stderr=subprocess.DEVNULL, env={**os.environ, "DOTNET_GCHeapHardLimit": hex(HEAP)})
    try:
        for _ in range(500):
            try:
                connect(port, 1).close()
                break
            except ConnectionError:
                time.sleep(.01)
        if (answers := answering(port)) != SLOTS:
            return f"before any error {answers} of {SLOTS} slots answered"
        for count in range(1, 11):
            burst(port)
            if (answers := answering(port)) != SLOTS:
                return f"after {count} bursts {answers} of {SLOTS} slots answered"
        with connect(port, 5) as peer:
            errors = ask(peer, b"/errors")
        # Fewer errors than slots could not show that a slot survives one.
        if errors <= SLOTS:
            return f"only {errors} connections ran out of memory"
        print(f"{SLOTS} slots served after {errors} connections ran out of memory", flush=True)
    finally:
        server.kill()
        server.wait()


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copy(ROOT / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("bin", "obj"))
    if error := run(work):
        raise RuntimeError(error)
    source = (work / SERVER).read_text()
    for name, (old, new, message) in CHANGES.items():
        if source.count(old) != 1:
            raise RuntimeError(f"cannot apply: {name}")
        (work / SERVER).write_text(source.replace(old, new))
        error = run(work)
        if error is None or message not in error or error.startswith("before"):
            raise RuntimeError(f"not caught: {name}: {error}")
        print(f"caught: {name}: {error}", flush=True)
