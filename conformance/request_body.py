"""Stream a request through a real connection and observe dispatch before EOF."""
import argparse
from dataclasses import dataclass
import select
import socket
import subprocess

NEXT = b"GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n"
TAIL = b"\r\n2\r\nbc\r\n0\r\nX-End: yes\r\n\r\n"


@dataclass(frozen=True)
class Case:
    action: str
    chunked: bool
    expect: bool
    closing: bool = False
    cut: int | None = None

    @property
    def head(self):
        return (b"POST / HTTP/1.1\r\nHost: test\r\n"
                + (b"Expect: 100-continue\r\n" if self.expect else b"")
                + (b"Connection: close\r\n" if self.closing else b"")
                + (b"Transfer-Encoding: chunked" if self.chunked else b"Content-Length: 3")
                + b"\r\n\r\n")


def schedules():
    for chunked in (False, True):
        for expect in (False, True):
            yield Case("stop", chunked, expect)
            for action in ("drain", "read"):
                for closing in (False, True):
                    yield Case(action, chunked, expect, closing)
        for cut in range(len(TAIL if chunked else b"bc")):
            yield Case("drain", chunked, False, cut=cut)


def event(proc):
    if not select.select([proc.stdout], [], [], 8)[0]:
        raise ValueError("No application event while the peer withheld content")
    line = proc.stdout.readline()
    if not line.endswith(b"\n"):
        raise ValueError(f"Incomplete event {line!r}")
    return line[:-1].decode("ascii")


def expect_event(proc, expected):
    got = event(proc)
    if got != expected:
        raise ValueError(f"Expected {expected}, observed {got}")


def response(reader, expected, close=False):
    try:
        status = reader.readline()
    except ConnectionResetError as error:
        raise ValueError(f"Connection reset while reading expected status {expected}") from error
    if not status.startswith(f"HTTP/1.1 {expected} ".encode()) or not status.endswith(b"\r\n"):
        raise ValueError(f"Unexpected status {status!r}, expected {expected}")
    fields = []
    while (line := reader.readline()) != b"\r\n":
        if not line.endswith(b"\r\n"):
            raise ValueError(f"Incomplete field {line!r}")
        fields.append(line.lower().rstrip())
    if (b"connection: close" in fields) != close:
        raise ValueError(f"Incorrect close indication {fields!r}")
    if expected in (200, 400) and b"content-length: 0" not in fields:
        raise ValueError(f"Missing zero length {fields!r}")


def observe(command, case):
    with subprocess.Popen([*command, case.action], bufsize=0, stdout=subprocess.PIPE) as proc:
        try:
            port = int(event(proc))
            with socket.create_connection(("127.0.0.1", port), timeout=8) as sock, sock.makefile("rb") as reader:
                sock.sendall(case.head)
                if case.expect:
                    response(reader, 100)
                expect_event(proc, "head")
                sock.sendall(b"1;x=y\r\na" if case.chunked else b"a")
                expect_event(proc, "first")
                if case.action == "stop":
                    # The client waits for the final response. Draining here would stall.
                    expect_event(proc, "partial")
                    response(reader, 200, True)
                else:
                    tail = TAIL if case.chunked else b"bc"
                    if case.cut is not None:
                        sock.sendall(tail[:case.cut])
                        sock.shutdown(socket.SHUT_WR)
                        response(reader, 400, True)
                    else:
                        sock.sendall(tail + (b"" if case.closing else NEXT))
                        expect_event(proc, f"complete {int(case.chunked)}")
                        response(reader, 200, case.closing)
                        if not case.closing:
                            expect_event(proc, "next")
                            response(reader, 204, True)
                try:
                    if reader.read(1):
                        raise ValueError("Unexpected additional response")
                except ConnectionResetError as error:
                    raise ValueError("Connection reset after the expected response while waiting for EOF") from error
            data, _ = proc.communicate(timeout=8)
            if data or proc.returncode:
                raise ValueError(f"Unexpected application output {data!r} or exit {proc.returncode}")
        finally:
            if proc.poll() is None:
                proc.kill()


def check(command):
    count = 0
    for case in schedules():
        try:
            observe(command, case)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise ValueError(f"{case} {error}") from error
        count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} request body schedules.")
