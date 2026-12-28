"""Close an ordered loopback relay after k complete replies from a public origin."""
from pathlib import Path
import socket
import subprocess
import sys

from conformance.pipeline import TIMEOUT
from tests.interop import server
from tests.library.clients import STREAMING
from tests.library.consumers import EXAMPLES

MISSING = b"Not found"


def origin_reply(reader, head, closing):
    # The example apps return "Not found" for all three targets. Check
    # framing before borrowing the head for the downstream connection.
    status = reader.readline()
    if not status.startswith(b"HTTP/1.1 404 ") or not status.endswith(b"\r\n"):
        raise ValueError(f"Unexpected origin status {status!r}")
    fields = []
    while (line := reader.readline()) != b"\r\n":
        if not line.endswith(b"\r\n") or len(fields) >= 100:
            raise ValueError("Incomplete or excessive origin fields")
        fields.append(line)
    names = [line.partition(b":")[0].lower() for line in fields]
    lengths = [line.partition(b":")[2].strip() for line in fields if line.lower().startswith(b"content-length:")]
    if lengths != [str(len(MISSING)).encode()] or b"transfer-encoding" in names or b"connection" in names:
        raise ValueError(f"Unexpected origin fields {fields!r}")
    data = b"" if head else reader.read(len(MISSING))
    if not head and data != MISSING:
        raise ValueError(f"Unexpected origin content {data!r}")
    if closing:
        fields.append(b"Connection: close\r\n")
    return status + b"".join(fields) + b"\r\n" + data


def relay(origin, command, count):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        host = f" HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode()
        batch = b"HEAD /1" + host + b"GET /2" + host + b"OPTIONS *" + host
        with subprocess.Popen([*command, "--pipeline", str(port), "read"], stdout=subprocess.PIPE) as proc:
            try:
                with listener.accept()[0] as client, client.makefile("rb") as downstream:
                    client.settimeout(TIMEOUT)
                    if downstream.read(len(batch)) != batch:
                        raise ValueError("Expected complete pipeline before first response")
                    with socket.create_connection(("127.0.0.1", origin), timeout=TIMEOUT) as peer, peer.makefile("rb") as reader:
                        peer.sendall(batch)
                        # Observe all three origin finals even when only a prefix
                        # reaches the client. Unanswered does not mean unprocessed.
                        replies = [origin_reply(reader, i == 1, i == count) for i in range(1, 4)]
                    client.sendall(b"".join(replies[:count]))
                    if downstream.read(1):
                        raise ValueError("Request after closing final")
                output, _ = proc.communicate(timeout=TIMEOUT)
                content = f"404 {len(MISSING)} {sum(MISSING)} 0\n".encode()
                expected = b"404 0 0 0\n" + content * (count - 1)
                expected += b"end 1 0\n" if count == 3 else b"end 0 0\n"
                if proc.returncode or output != expected:
                    raise ValueError(f"exit {proc.returncode}, expected {expected!r}, got {output!r}")
            finally:
                if proc.poll() is None:
                    proc.kill()


if __name__ == "__main__":
    # Name csharp and blood to run without Rattle's native build.
    names = sys.argv[1:] or list(EXAMPLES)
    for entry in (STREAMING["rattle"][0], EXAMPLES["rattle"][0][0]) if "rattle" in names else ():
        binary = Path(entry)
        if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
            raise ValueError(f"Rattle verdict mismatch for {binary}")
    for origin in names:
        program, port = EXAMPLES[origin]
        with server([*program, str(port)], port):
            for name in names:
                command = STREAMING[name]
                for count in range(1, 4):
                    relay(port, command, count)
                print(name, "to", origin, "origin completed three, relay delivered one, two or three")
