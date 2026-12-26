"""Check .NET listener capacity after allocation errors and isolated test faults."""
from contextlib import contextmanager, ExitStack
from http.client import parse_headers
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


def reply(peer):
    # One response at a time. A split multi-digit count must not look smaller.
    with peer.makefile("rb") as reader:
        line = reader.readline()
        if not line.startswith(b"HTTP/1.1 200 "):
            raise ConnectionError(repr(line))
        length = int(parse_headers(reader)["Content-Length"])
        data = reader.read(length)
        if len(data) != length:
            raise ConnectionError(f"short reply: {data!r}")
        return data.decode("ascii")


def ask(peer, target=b"/"):
    peer.sendall(b"GET %s HTTP/1.1\r\nHost: a\r\n\r\n" % target)
    return reply(peer)


def connect(port, wait):
    peer = socket.create_connection(("127.0.0.1", port), wait)
    peer.settimeout(wait)
    return peer


# Hold every connection open, so each answer needs a slot of its own.
def answering(port):
    with ExitStack() as stack:
        peers = []
        for _ in range(SLOTS):
            try:
                peer = stack.enter_context(connect(port, 5))
                if ask(peer) != "0":
                    raise ValueError("unexpected GET body")
                peers.append(peer)
            except OSError:
                break
        # Revisit the original sockets. A listener that closes a peer after
        # every reply could otherwise recycle one slot and pass.
        answers = 0
        for peer in peers:
            try:
                if ask(peer) != "0":
                    raise ValueError("unexpected second GET body")
                answers += 1
            except OSError:
                pass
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


def build(work):
    result = subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "--disable-build-servers",
                             "--verbosity", "quiet"], cwd=work, timeout=180, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)


@contextmanager
def listener(work, mode=None):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    command = ["dotnet", work / "tests/library/csharp/bin/Release/net11.0/Checks.dll", "slots", str(port), str(SLOTS)]
    env = os.environ.copy()
    if mode:
        command.append(mode)
    else:
        env["DOTNET_GCHeapHardLimit"] = hex(HEAP)
    server = subprocess.Popen(command, env=env)
    try:
        for _ in range(500):
            try:
                connect(port, 1).close()
                break
            except ConnectionError:
                time.sleep(.01)
        else:
            raise RuntimeError("listener did not start")
        yield port
    finally:
        server.kill()
        server.wait()


def allocation(work):
    with listener(work) as port:
        if (answers := answering(port)) != SLOTS:
            return f"before any error {answers} of {SLOTS} slots answered"
        for count in range(1, 11):
            burst(port)
            if (answers := answering(port)) != SLOTS:
                return f"after {count} bursts {answers} of {SLOTS} slots answered"
        with connect(port, 5) as peer:
            errors = int(ask(peer, b"/errors"))
        # Fewer errors than slots could not show that a slot survives one.
        if errors <= SLOTS:
            return f"only {errors} connections ran out of memory"
        print(f"{SLOTS} slots served after {errors} connections ran out of memory", flush=True)


def reserve(peer, path, chunked=False):
    framing = "Transfer-Encoding: chunked" if chunked else "Content-Length: 3"
    peer.sendall(f"POST {path} HTTP/1.1\r\nHost: a\r\n{framing}\r\nExpect: 100-continue\r\n\r\n".encode())
    with peer.makefile("rb") as reader:
        if reader.readline() != b"HTTP/1.1 100 Continue\r\n" or reader.readline() != b"\r\n":
            raise ValueError("missing grant")


def finish(peers):
    for peer in peers:
        peer.sendall(b"abc")
        if reply(peer) != "3":
            raise ValueError("held upload failed")


def recovery(work, mode):
    # The other slots cannot serve a successor until we send their bodies.
    # The fourth must return from the reporter to answer the state query.
    with listener(work, mode) as port, ExitStack() as stack:
        held = [stack.enter_context(connect(port, 5)) for _ in range(SLOTS - 1)]
        for peer in held:
            reserve(peer, "/hold")
        reports = []
        for i in range(1, 2 * SLOTS + 1):
            path = f"/fail/{i}"
            with connect(port, 5) as peer:
                reserve(peer, path, chunked=i % 2 == 0)
                peer.sendall(b"3\r\nabc\r\n0\r\n\r\n" if i % 2 == 0 else b"abc")
                if peer.recv(1):
                    raise ValueError("unexpected response to injected failure")
            reports.append(f"InvalidOperationException:{path}:0:3")
            with connect(port, 5) as next_peer:
                try:
                    state = ask(next_peer, b"/state")
                except TimeoutError:
                    # A dead listener or stalled process cannot pass the control.
                    finish(held)
                    return f"lost slot after fault {i}, {len(held)} held uploads completed"
            expected = f"3 {i} {','.join(reports)}"
            if state != expected:
                return f"after {path}: {state!r}, expected {expected!r}"

        held.append(stack.enter_context(connect(port, 5)))
        reserve(held[-1], "/hold")
        finish(held)
        # A second round on the same peers crosses each exchange's cleanup.
        for peer in held:
            state = ask(peer, b"/state")
        if state != f"{3*SLOTS} {len(reports)} {','.join(reports)}":
            raise ValueError(f"after all uploads: {state!r}")
        print(f"{mode}: {len(reports)} reports, {SLOTS} active slots, full budget restored", flush=True)


def replace(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError(f"cannot locate {old!r}")
    return source.replace(old, new)


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copy(ROOT / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("bin", "obj"))
    build(work)
    if error := allocation(work):
        raise RuntimeError(error)

    # Inject only in this temporary copy, after the body has been read but
    # before the application exception boundary. Record the live balance.
    app = work / "src/csharp/ServerApplication.cs"
    anchor = "var request = new HttpRequest(head.Method, head.Target, head.Path, head.Authority, headers!,\n"
    injected = ('if (head.Path.StartsWith("/fail/", StringComparison.Ordinal))\n'
                '            throw new InvalidOperationException($"{head.Path}:{_budget.Available}");\n'
                '        ' + anchor)
    app.write_text(replace(app.read_text(), anchor, injected))
    build(work)
    for mode in ("report", "throw"):
        if error := recovery(work, mode):
            raise RuntimeError(error)
    source = (work / SERVER).read_text()
    for name, (old, new, message) in CHANGES.items():
        (work / SERVER).write_text(replace(source, old, new))
        build(work)
        error = recovery(work, "throw")
        if error != f"lost slot after fault 1, {SLOTS - 1} held uploads completed":
            raise RuntimeError(f"not caught: {name}: {error}")
        print(f"caught: {name}: {error}", flush=True)
        error = allocation(work)
        if error is None or message not in error or error.startswith("before"):
            raise RuntimeError(f"not caught: {name}: {error}")
        print(f"caught: {name}: {error}", flush=True)

    # Keep capacity and the final balance unchanged. Only the callback can
    # tell whether cleanup came too late or the same fault was reported twice.
    notify = "settings.ConnectionError?.Invoke(ex);"
    release = "finally\n            {\n                fields.Clear();\n                reservation.Release(PendingApplication);"
    late = replace(source, notify, "if (ex is not InvalidOperationException) " + notify)
    late = replace(late, release,
                   "catch (InvalidOperationException ex) { options.ConnectionError?.Invoke(ex); throw; }\n"
                   "            " + release)
    twice = replace(source, notify, notify + " " + notify)
    first = "InvalidOperationException:/fail/1:0:"
    for name, variant, seen in (("late", late, first + "0"), ("twice", twice, f"{first}3,{first}3")):
        (work / SERVER).write_text(variant)
        build(work)
        error = recovery(work, "report")
        if error != f"after /fail/1: '3 1 {seen}', expected '3 1 {first}3'":
            raise RuntimeError(f"not caught: {name}: {error}")
        print(f"caught: {name}: {error}", flush=True)
