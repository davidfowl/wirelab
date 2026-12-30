"""Exercise all nine public client/server pairs with buffered and streaming bodies."""
from pathlib import Path
import socket
import subprocess
import sys

from tests.interop import server
from tests.library.consumers import EXAMPLES

CLIENTS = {
    "csharp": ["dotnet", "examples/client/csharp/bin/Release/net11.0/ClientExample.dll"],
    "blood": ["examples/client/blood/client"],
    "rattle": ["src/rattle/bazel-bin/client_example"],
}
STREAMING = {
    "csharp": ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"],
    "blood": ["tests/library/blood/checks"],
    "rattle": ["src/rattle/bazel-bin/handler_checks"],
}
REQUESTS = ["GET", "/", "HEAD", "/", "POST", "/echo", "GET", "/", "GET", "/missing"]
EXPECTED = (b"200 12\nHello World!200 0\n200 5\na\x00\xff\r\n"
            b"200 12\nHello World!404 9\nNot found")


def run_client(command, port, args):
    return subprocess.run([*command, str(port), "paths", *args], capture_output=True, timeout=15)


def stream_echo(name, origin, port):
    command = STREAMING[name]
    echo = subprocess.run([*command, "--upload-echo", str(port)], capture_output=True, timeout=40)
    assert echo.returncode == 0 and echo.stdout == (
        b"Four streamed uploads and downloads of 262171 bytes plus successor passed\n"
    ), (name, origin, echo.returncode, echo.stdout[:120], echo.stderr[:400])
    return echo.stdout.decode().strip()


def invalid(command):
    # A local request error cannot leave a partial request line on the wire.
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(5)
        empty = subprocess.run([*command, str(listener.getsockname()[1]), "expect", "PUT", "/"],
                               capture_output=True, timeout=15)
        with listener.accept()[0] as peer:
            peer.settimeout(5)
            assert peer.recv(1) == b"" and empty.returncode == 1 and not empty.stdout
        for method, target in (("GET", "/bad path"), ("GET", "/bad%"), ("CONNECT", "/"),
                               ("GET", "*"), ("G ET", "/"), ("GET", "/" + "a" * 8192)):
            proc = run_client(command, listener.getsockname()[1], [method, target])
            with listener.accept()[0] as peer:
                peer.settimeout(5)
                assert peer.recv(1) == b"", (method, target[:20])
            assert proc.returncode == 1 and not proc.stdout, proc.stderr[:200]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    # Name csharp and blood to run without Rattle's native build.
    names = sys.argv[1:] or list(CLIENTS)
    for entry in (CLIENTS["rattle"][0], STREAMING["rattle"][0], EXAMPLES["rattle"][0][0]) if "rattle" in names else ():
        binary = Path(entry)
        assert binary.read_bytes() == binary.with_suffix(".verdict").read_bytes()
    for name in names:
        invalid(CLIENTS[name])
        print(name, "seven invalid requests rejected before any output")
    for origin in names:
        program, port = EXAMPLES[origin]
        with server([*program, str(port)], port):
            for name in names:
                print(name, "to", origin, stream_echo(name, origin, port))
            for name in names:
                command = CLIENTS[name]
                result = run_client(command, port, REQUESTS)
                assert result.returncode == 0 and result.stdout == EXPECTED, (
                    name, origin, result.returncode, result.stdout[:120], result.stderr[:120])
                grant = subprocess.run([*command, str(port), "expect", "POST", "/echo", "GET", "/"],
                                       capture_output=True, timeout=15)
                assert grant.returncode == 0 and grant.stdout == (
                    b"200 5\na\x00\xff\r\nready\n200 12\nHello World!ready\n"
                ), (name, origin, grant.returncode, grant.stdout[:120], grant.stderr[:120])
                print(name, "to", origin, "five ordinary exchanges plus Expect echo and successor")
