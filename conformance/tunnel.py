"""Exercise a distinct CONNECT destination on an existing HTTP/1.1 connection."""
import argparse
from dataclasses import dataclass
import select
import socket
import subprocess

if __package__:
    from .source import receive
else:
    from source import receive

TIMEOUT = 10
FINALS = b"HTTP/1.1 204 No Content\r\n\r\n" * 2
HINT = b"HTTP/1.1 103 Early Hints\r\n\r\n"
OUTGOING = b"client\x00\xff"
INCOMING = b"HTTP/1.1 204 No Content\r\n\r\n\x00\xff"


@dataclass(frozen=True)
class Case:
    destination: str
    status: int | None
    hint: bool = False
    delay: bool = False
    closing: bool = False
    compat: bool = False
    closing_hint: bool = False

    @property
    def granted(self):
        return (self.status is not None and 200 <= self.status < 300
                and not self.closing_hint and (not self.closing or self.compat))


def cases():
    # Local 8192-octet request-line budget excludes CRLF.
    limit = "a" * (8192 - len("CONNECT :80 HTTP/1.1")) + ":80"
    for value in ("origin.test:443", "[::1]:8443", "127.0.0.1:80", "EXAMPLE.test:00080",
                  "[v1.a]:65535", "a%62.test:1234", limit):
        yield Case(value, 200)
        yield Case(value, 299, hint=True)
    for code in (200, 299, 300, 403, 407, 502):
        yield Case("origin.test:443", code, hint=True, delay=True)
    for compat in (False, True):
        for status in (200, 201, 204, 299, 300, 403, 502):
            yield Case("origin.test:443", status, closing=True, compat=compat, delay=status == 200)
        yield Case("origin.test:443", 200, closing_hint=True, compat=compat)
    for value in ("", "origin.test", "a:", ":80", "x:65536", "x:port", "a:80/", "a:80?q",
                  "a:80#x", "http://example.test:80", "user@host:80", "a%2:80", "[::1]", "b" + limit):
        yield Case(value, None)


def batch(port):
    host = f" HTTP/1.1\r\nHost: localhost:{port}\r\n\r\n".encode()
    return b"HEAD /1" + host + b"GET /2" + host


def request(destination):
    target = destination.encode("ascii")
    return b"CONNECT " + target + b" HTTP/1.1\r\nHost: " + target + b"\r\n\r\n"


def dialog(peer, port, case):
    peer.settimeout(TIMEOUT)
    receive(peer, batch(port))
    peer.sendall(FINALS)
    if case.status is None:
        # Invalid destinations must leave the original authority usable.
        receive(peer, batch(port))
        peer.sendall(FINALS)
        expected = b"invalid\n"
    else:
        receive(peer, request(case.destination))
        head = HINT if case.hint else b""
        if case.closing_hint:
            head = HINT[:-2] + b"Connection: close\r\n\r\n"
        head += f"HTTP/1.1 {case.status} Status\r\n".encode()
        if case.closing:
            head += b"Connection: close\r\n"
        head += b"\r\n" if case.status < 300 else b"Content-Length: 0\r\n\r\n"
        if case.delay:
            peer.sendall(head[:-1])
            if select.select([peer], [], [], 0.1)[0]:
                raise ValueError("client sent data or closed before the last LF")
            head = head[-1:]
        peer.sendall(head + (INCOMING if case.granted else b""))
        if case.granted:
            receive(peer, OUTGOING)
            expected = f"switched {case.status}\n".encode() + INCOMING
        else:
            expected = b"refused\n"
    peer.shutdown(socket.SHUT_WR)
    if peer.recv(1):
        raise ValueError("unexpected bytes after exchange")
    return expected


def observe(command, case):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        operation = "--tunnel-compat" if case.compat else "--tunnel"
        with subprocess.Popen([*command, operation, str(port), case.destination], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                proc.stdin.write(OUTGOING)
                proc.stdin.close()
                proc.stdin = None
                with listener.accept()[0] as peer:
                    expected = dialog(peer, port, case)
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
            raise ValueError(f"case {index} target {case.destination[:40]!r} status {case.status}: {error}") from error
    return len(schedules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} CONNECT destination checks.")
