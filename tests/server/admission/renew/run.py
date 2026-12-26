"""One delayed return at capacity. No sustained load or changes to the servers."""
import argparse
import base64
from contextlib import ExitStack, contextmanager
import hashlib
import json
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time
from xml.sax.saxutils import quoteattr

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response
from tests.library.idle_slots import BUSY_PAUSE_MS, IDLE_MS, LIMIT, SLOTS

APP = Path("examples/client/reuse")
CLIENT = APP / "bin/Release/net11.0/Reuse.dll"
HANDLER = Path("src/rattle/bazel-bin/handler_checks")


def require(condition, message):
    if not condition:
        raise ValueError(message)


@contextmanager
def process(dll, port):
    with subprocess.Popen(["dotnet", dll, str(port)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.kill()


def offer(child, path):
    child.stdin.write(path + b"\n")
    child.stdin.flush()


def check_reply(child, sockets, ends, body):
    require(select.select([child.stdout], [], [], 12)[0], "no client result")
    line = child.stdout.readline()
    expected = f"{sockets} {ends} 200 ".encode() + base64.b64encode(body) + b"\n"
    require(line == expected, f"expected connection {sockets} and {ends} idle ends")


def finish(child, code=0):
    child.stdin.close()
    require(child.wait(timeout=12) == code, "wrong process result")
    require(child.stdout.read() == b"", "unexpected extra response")
    return child.stderr.read().strip()


def altered(work, replay=False):
    # Change one decision per disposable build. The replay mutant catches
    # all I/O failures here. Only the empty-EOF witness is used in TLC.
    for name in ("Program.cs", "GetSession.cs", "Reuse.csproj"):
        text = (APP / name).read_text()
        if name == "GetSession.cs":
            if replay:
                submit = 'var reply = await http.SendAsync(new ClientRequest("GET", path), cancellation);'
                require(text.count(submit) == 1, "submission boundary changed")
                text = text.replace(submit, """ClientResponse reply;
            try { reply = await http.SendAsync(new ClientRequest("GET", path), cancellation); }
            catch (IOException) when (Connections == 1)
            {
                await DisconnectAsync();
                return await GetAsync(path, cancellation);
            }""")
            else:
                branch = """                if (await IdleEndAsync(tcp!.Client, cancellation))
                {
                    IdleEnds++;
                    await DisconnectAsync();
                }"""
                require(text.count(branch) == 1, "pre-send boundary changed")
                text = text.replace(branch, "")
        if name == "Reuse.csproj":
            # A project rebuild after a commit can change the embedded
            # revision even when the library sources are identical.
            reference = '<ProjectReference Include="../../../src/csharp/Http11/Http11.csproj" />'
            require(text.count(reference) == 1, "unexpected project reference")
            library = quoteattr(str(CLIENT.with_name("Http11.dll").resolve()))
            text = text.replace(reference, f'<Reference Include="Http11" HintPath={library} />')
        (work / name).write_text(text)
    subprocess.run(["dotnet", "build", work / "Reuse.csproj", "-c", "Release", "-v:q"],
                   timeout=120, check=True)
    binary = work / "bin/Release/net11.0/Reuse.dll"
    require(binary.with_name("Http11.dll").read_bytes() == CLIENT.with_name("Http11.dll").read_bytes(),
            "altered caller uses a different library")
    return binary


def measure(port, name, path, body, dll, replace, pressure):
    def peer():
        sock = stack.enter_context(socket.create_connection(("127.0.0.1", port), timeout=6))
        return sock, stack.enter_context(sock.makefile("rb"))

    with ExitStack() as stack:
        get = request(b"GET", path)
        # A verified response proves the peer owns a slot. A partial second
        # request keeps it active, leaving only the delayed caller eligible.
        held = []
        for _ in range(SLOTS[name] - 1):
            sock, reader = peer()
            sock.sendall(get)
            response(reader, 200, body)
            sock.sendall(get[:1])
            held.append((sock, reader))
        with process(dll, port) as child:
            first = time.monotonic_ns()
            offer(child, path)
            # The .NET client has the first result. Delay consumption by
            # the application until the waiting client has been served.
            require(select.select([child.stdout], [], [], 6)[0], "missing first result")
            available = time.monotonic_ns()
            if pressure:
                waiter, stream = peer()
                waiter.sendall(request(b"GET", path, b"Connection: close\r\n"))
                response(stream, 200, body)
                admitted = time.monotonic_ns()
                require(stream.read(1) == b"", "waiter did not close")
                require((admitted - available) / 1e9 < LIMIT, "waiter exceeded one second")
                require((admitted - first) / 1e6 >= IDLE_MS - int(name == "csharp"),
                        "idle retirement began too soon")
            else:
                time.sleep(.25)
            check_reply(child, 1, 0, body)
            verified = time.monotonic_ns()
            time.sleep(BUSY_PAUSE_MS / 1000)
            ready = time.monotonic_ns()
            offer(child, path)
            if pressure and not replace:
                require(finish(child, 1) == b"IOException", "plain reuse must fail")
            else:
                check_reply(child, 1 + int(pressure), int(pressure), body)
                require(not finish(child), "unexpected client diagnostic")
            end = time.monotonic_ns()
        for sock, reader in held:
            sock.sendall(get[1:])
            response(reader, 200, body)
    return dict(server=name, replacement=replace, pressure=pressure, held=len(held),
                idle_upper_ms=(admitted - first) / 1e6 if pressure else None,
                waiter_ms=(admitted - available) / 1e6 if pressure else None,
                pause_ms=(ready - verified) / 1e6, follow_and_exit_ms=(end - ready) / 1e6,
                result="plain reuse failed" if pressure and not replace else "verified")


def run(names, work, output):
    require(__debug__, "the existing response validator requires assertions")
    baseline = altered(work)
    with output.open("x") as log:
        for name in names:
            command, port = EXAMPLES[name]
            path, body = b"/", HELLO
            if name == "rattle":
                require(HANDLER.read_bytes() == HANDLER.with_suffix(".verdict").read_bytes(),
                        "native handler does not match its verdict")
                command, path, body = [str(HANDLER)], b"/200", b"abc"
            binary = Path(command[-1])
            files = [binary, CLIENT, baseline, CLIENT.with_name("Http11.dll")]
            if name == "csharp":
                files.append(binary.with_name("Http11.dll"))
            hashes = [hashlib.sha256(f.read_bytes()).hexdigest() for f in files]
            for replace, pressure in ((False, True), (True, True), (True, False)):
                with server([*command, str(port)], port):
                    row = measure(port, name, path, body, CLIENT if replace else baseline,
                                  replace, pressure)
                print(json.dumps(dict(row, sha256=hashes)), file=log, flush=True)
                print(row, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("servers", nargs="+", choices=EXAMPLES)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        run(args.servers, Path(tmp), args.output)
