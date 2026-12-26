"""Check what the three public clients send, and which replies they take, byte for byte.

evidence/RFC9112.md cites these cases by name. Each case runs with the replies in one write
and in single bytes. The peer compares the whole request, so an extra byte fails too."""
from dataclasses import dataclass
import os
import socket
import subprocess
import sys

from tests.library.clients import CLIENTS

TIMEOUT = 15
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
NONE = b"HTTP/1.1 204 No Content\r\n\r\n"
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
BODY = b"a\x00\xff\r\n"
CHUNKS = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n"


@dataclass(frozen=True)
class Exchange:
    """One request as the wire must show it. PORT stands for the listener's port."""
    method: str
    target: str
    fields: bytes = b""
    body: bytes = b""
    reply: bytes = OK
    grant: bytes = b""

    def head(self, port):
        # Host comes first and repeats the authority. The version is 1.1. Nothing else is there.
        return (f"{self.method} {self.target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n".encode()
                + self.fields + b"\r\n")


def good(name, *exchanges, out, mode="paths"):
    return name, mode, exchanges, out, True


def refused(name, *replies):
    """The client reports nothing for a refused reply, and never sends the request after it."""
    return [(name, "paths", (Exchange("GET", "/1", reply=reply), Exchange("GET", "/2")), b"", False)
            for reply in replies]


def length(*fields):
    return b"HTTP/1.1 200 OK\r\n" + b"".join(b"Content-Length: " + field + b"\r\n" for field in fields) + b"\r\nok"


CASES = [
    good("requests in order on one connection", Exchange("GET", "/a?b=%20"),
         Exchange("HEAD", "/", reply=b"HTTP/1.1 200 OK\r\nContent-Length: 900\r\n\r\n"), Exchange("GET", "/c", reply=NONE),
         out=b"200 2\nok200 0\n204 0\n"),
    good("a body that ends in CR LF", Exchange("POST", "/echo", b"Content-Length: 5\r\n", BODY), Exchange("GET", "/"),
         out=b"200 2\nok200 2\nok"),
    good("a PUT with no content", Exchange("PUT", "/", b"Content-Length: 0\r\n"), Exchange("GET", "/"),
         out=b"200 2\nok200 2\nok"),
    good("a PATCH with no content", Exchange("PATCH", "/", b"Content-Length: 0\r\n"), Exchange("GET", "/"),
         out=b"200 2\nok200 2\nok"),
    good("a DELETE with no content", Exchange("DELETE", "/"), Exchange("GET", "/"), out=b"200 2\nok200 2\nok"),
    good("OPTIONS for the whole server", Exchange("OPTIONS", "*"), Exchange("OPTIONS", "/"), out=b"200 2\nok200 2\nok"),
    good("100-continue with content", Exchange("POST", "/echo", b"Expect: 100-continue\r\nContent-Length: 5\r\n", BODY, grant=GRANT),
         Exchange("GET", "/"), out=b"200 2\nokready\n200 2\nokready\n", mode="expect"),
    good("a reason phrase that says something else", Exchange("GET", "/1", reply=b"HTTP/1.1 200 Not Found\r\nContent-Length: 2\r\n\r\nok"),
         Exchange("GET", "/2", reply=b"HTTP/1.1 404 OK\r\nContent-Length: 0\r\n\r\n"),
         Exchange("GET", "/3", reply=b"HTTP/1.1 200 \r\nContent-Length: 2\r\n\r\nok"), out=b"200 2\nok404 0\n200 2\nok"),
    *refused("a folded field in a reply",
             b"HTTP/1.1 200 OK\r\nX-A: one\r\n two\r\nContent-Length: 2\r\n\r\nok",
             b"HTTP/1.1 200 OK\r\nX-A: one\r\n\ttwo\r\nContent-Length: 2\r\n\r\nok",
             # A reader that drops the second line sees length 2. One that joins it sees "2 3".
             b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n 3\r\n\r\nok",
             # One that takes it for a field of its own sees a length that the sender put inside X-A.
             b"HTTP/1.1 200 OK\r\nX-A: one\r\n Content-Length: 2\r\n\r\nok"),
    *refused("a folded trailer in a reply", CHUNKS + b"X-A: one\r\n two\r\n\r\n"),
    *refused("an invalid length in a reply", length(b"+2"), length(b"-2"), length(b"2x"), length(b"0x2"), length(b""),
             length(b"2 2"), length(b"2, 3"), length(b"2", b"3"), length(b"2", b"x")),
]


def read(peer, size):
    data = b""
    try:
        while len(data) < size and (part := peer.recv(size - len(data))):
            data += part
    except TimeoutError:
        pass  # Report what did arrive.
    return data


def send(peer, data, step):
    step = step or len(data) or 1
    for start in range(0, len(data), step):
        peer.sendall(data[start:start + step])


def dialog(peer, exchanges, port, accepted, step):
    for exchange in exchanges if accepted else exchanges[:1]:
        for expected, answer in ((exchange.head(port), exchange.grant), (exchange.body, exchange.reply)):
            actual = read(peer, len(expected))
            assert actual == expected, f"sent {actual!r}, expected {expected!r}"
            try:
                send(peer, answer, step)
            except (BrokenPipeError, ConnectionResetError):
                assert not accepted, "closed during a valid reply"  # A refusal can come before the last byte.
    try:
        extra = peer.recv(100)
    except ConnectionResetError:
        assert not accepted, "reset after the last reply"  # Closed with part of the refused reply unread.
        extra = b""
    except TimeoutError:
        raise AssertionError("still waiting after the last reply") from None
    assert not extra, f"sent {extra!r} after the last expected byte"


def exercise(command, case, step):
    name, mode, exchanges, out, accepted = case
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        # In "sections" mode the client numbers the targets itself.
        words = [word for exchange in exchanges for word in (exchange.method, exchange.target)[:1 if mode == "sections" else 2]]
        with subprocess.Popen([*command, str(port), mode, *words], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                with listener.accept()[0] as peer:
                    peer.settimeout(TIMEOUT)
                    peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    dialog(peer, exchanges, port, accepted, step)
                output, _ = proc.communicate(timeout=TIMEOUT)
            finally:
                if proc.poll() is None:
                    proc.kill()
    assert output == out, f"reported {output!r}, expected {out!r}"
    assert (proc.returncode == 0) == accepted, f"exit {proc.returncode}"


def failures(command, cases=CASES):
    """One line for each case that does not hold."""
    found = []
    for case in cases:
        for step in (None, 1):
            try:
                exercise(command, case, step)
            except (AssertionError, OSError, subprocess.SubprocessError) as error:
                found.append(f"{case[0]}: {error or type(error).__name__}")
                break
    return found


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    # "rust" is a rustc build of the Rattle client, named by RUST_CLIENT. It carries no native verdict.
    commands = dict(CLIENTS, rust=[os.environ.get("RUST_CLIENT", "")])
    failed = False
    for name in sys.argv[1:] or CLIENTS:
        found = failures(commands[name])
        failed |= bool(found)
        print(name, *found, sep="\n  ") if found else print(name, len(CASES), "client cases passed, whole and bytewise", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
