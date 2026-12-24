"""Use only the public API examples in the nine buffered client/server pairs."""
from pathlib import Path
import socket
import subprocess

from tests.interop import server
from tests.library.consumers import EXAMPLES

CLIENTS = {
    "csharp": ["dotnet", "examples/client/csharp/bin/Release/net11.0/ClientExample.dll"],
    "blood": ["examples/client/blood/client"],
    "rattle": ["src/rattle/bazel-bin/client_example"],
}
REQUESTS = ["GET", "/", "HEAD", "/", "POST", "/echo", "GET", "/", "GET", "/missing"]
EXPECTED = (b"200 12\nHello World!200 0\n200 5\na\x00\xff\r\n"
            b"200 12\nHello World!404 9\nNot found")


def run_client(command, port, args):
    return subprocess.run([*command, str(port), "paths", *args], capture_output=True, timeout=15)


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
    for entry in (CLIENTS["rattle"][0], EXAMPLES["rattle"][0][0]):
        binary = Path(entry)
        assert binary.read_bytes() == binary.with_suffix(".verdict").read_bytes()
    for name, command in CLIENTS.items():
        invalid(command)
        print(name, "seven invalid requests rejected before any output")
    for origin, (program, port) in EXAMPLES.items():
        with server([*program, str(port)], port):
            echo = subprocess.run(["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll",
                                   "--upload-echo", str(port)], check=True, capture_output=True, timeout=40)
            print("C# to", origin, echo.stdout.decode().strip())
            for name, command in CLIENTS.items():
                result = run_client(command, port, REQUESTS)
                assert result.returncode == 0 and result.stdout == EXPECTED, (
                    name, origin, result.returncode, result.stdout[:120], result.stderr[:120])
                grant = subprocess.run([*command, str(port), "expect", "POST", "/echo", "GET", "/"],
                                       capture_output=True, timeout=15)
                assert grant.returncode == 0 and grant.stdout == (
                    b"200 5\na\x00\xff\r\nready\n200 12\nHello World!ready\n"
                ), (name, origin, grant.returncode, grant.stdout[:120], grant.stderr[:120])
                print(name, "to", origin, "five ordinary exchanges plus Expect echo and successor")
