"""Check per-request absolute-form serialization at a loopback forward proxy."""
import argparse
from dataclasses import dataclass
import re
import socket
import subprocess

if __package__:
    from .source import receive
else:
    from source import receive

TIMEOUT = 10
FINAL = b"HTTP/1.1 204 No Content\r\n\r\n"
FIRST = b"HEAD http://first.test/first HTTP/1.1\r\nHost: first.test\r\n\r\n"
DIRECT = b"OPTIONS * HTTP/1.1\r\nHost: proxy.test:8080\r\n\r\n"
POST = b"POST http://last.test/last HTTP/1.1\r\nHost: last.test\r\nContent-Length: 2\r\n\r\nok"
NEXT = b"GET /next HTTP/1.1\r\nHost: proxy.test:8080\r\n\r\n"


@dataclass(frozen=True)
class Case:
    method: str
    authority: str
    path: str
    target: str | None
    mode: str = "normal"


def cases():
    yield Case("GET", "Origin.test:080", "/a%2Fb?q=%3F", "http://Origin.test:080/a%2Fb?q=%3F")
    yield Case("GET", "origin.test", "/", "http://origin.test/")
    yield Case("HEAD", "[::1]:8081", "//a?x=?", "http://[::1]:8081//a?x=?")
    yield Case("GET", "[v1.a]:65535", "/?", "http://[v1.a]:65535/?")
    yield Case("GET", "a%62.test", "/:x@b", "http://a%62.test/:x@b")
    yield Case("OPTIONS", "origin.test", "*", "http://origin.test")
    yield Case("OPTIONS", "origin.test", "/", "http://origin.test/")
    # Request-line limit excludes CRLF. Charge the prefix and literal port.
    path = "/" + "a" * (8192 - len("GET http://x:80/ HTTP/1.1"))
    yield Case("GET", "x:80", path, "http://x:80" + path)
    yield Case("GET", "x:80", path + "a", None)
    host = "a" * (8192 - len("OPTIONS http:// HTTP/1.1"))
    yield Case("OPTIONS", host, "*", "http://" + host)
    yield Case("OPTIONS", host + "a", "*", None)
    for invalid in ("", ":80", "a:65536", "a:port", "[::1", "[v1.]", "a%", "a%2z",
                    "a/b", "a?q", "a#b", "name@a", "http://a", "a b", "é.test"):
        yield Case("GET", invalid, "/", None)
    for invalid in ("*", "", "x", "http://a/", "/a#b", "/a%"):
        yield Case("GET", "origin.test", invalid, None)
    yield Case("GET", "origin.test", "/", None, "header")


def batch(case):
    if case.target is None:
        return b""
    middle = f"{case.method} {case.target} HTTP/1.1\r\nHost: {case.authority}\r\n\r\n"
    return FIRST + middle.encode("ascii") + DIRECT


def dialog(peer, case):
    peer.settimeout(TIMEOUT)
    pending = batch(case)
    if pending:
        receive(peer, pending)
        peer.sendall(FINAL * 3)
    # For invalid input, observing POST first also checks atomic preflight.
    receive(peer, POST)
    peer.sendall(FINAL)
    receive(peer, NEXT)
    peer.sendall(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n")
    peer.shutdown(socket.SHUT_WR)
    if peer.recv(1):
        raise ValueError("unexpected bytes after successor")
    return b"3\n" if pending else b"0\n"


def check_trace(fault, state):
    """Reconstruct the actual request prefix from TLC and replay it against the wire oracle."""
    case, = (c for c in cases() if c.method == "OPTIONS" and c.target == "http://origin.test")
    messages = re.findall(r'\[path \|-> "([^"]*)", authority \|-> "([^"]*)", host \|-> "([^"]*)"\]', state)
    if len(messages) != (1 if fault == "peer" else 2):
        raise ValueError(f"unexpected Forward trace {state}")
    prefix = b"".join(f"{verb} http://{origin}{path} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode()
                      for verb, (path, origin, host) in zip(("HEAD", "OPTIONS"), messages))
    old, new = {
        "peer": (b"Host: first.test", b"Host: proxy.test:8080"),
        "stale": (b"http://origin.test HTTP/1.1\r\nHost: origin.test", b"http://first.test HTTP/1.1\r\nHost: first.test"),
        "slash": (b"http://origin.test ", b"http://origin.test/ "),
    }[fault]
    original = FIRST if fault == "peer" else batch(case).removesuffix(DIRECT)
    if prefix == original or prefix != original.replace(old, new):
        raise ValueError(f"unexpected {fault} prefix {prefix!r}")
    client, peer = socket.socketpair()
    with client, peer:
        client.sendall(prefix)
        client.shutdown(socket.SHUT_WR)
        try:
            receive(peer, original)
        except ValueError as exc:
            if "got b''" in str(exc):
                raise ValueError("detected EOF instead of wrong bytes") from exc
            print("Forward", fault, "rejected on the OPTIONS * batch")
            return
    raise ValueError("wire observer accepted a changed request")


def observe(command, case):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        args = ["--forward", str(listener.getsockname()[1]), case.method, case.authority, case.path, case.mode]
        with subprocess.Popen([*command, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                with listener.accept()[0] as peer:
                    expected = dialog(peer, case)
                out, err = proc.communicate(timeout=TIMEOUT)
                if proc.returncode or out != expected:
                    raise ValueError(f"exit {proc.returncode}, got {out[:80]!r} {err[:200]!r}")
            finally:
                if proc.poll() is None:
                    proc.kill()


def check(command):
    schedules = list(cases())
    for index, case in enumerate(schedules, 1):
        try:
            observe(command, case)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            raise ValueError(f"case {index} {case.method} {case.authority[:35]!r} {case.path[:35]!r}: {error}") from error
    return len(schedules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} forward proxy checks.")
