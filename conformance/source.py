"""Compare source ownership and the exact outgoing request over loopback."""
import argparse
from dataclasses import dataclass
import socket
import subprocess

GRANT = b"HTTP/1.1 103 Hint\r\n\r\nHTTP/1.1 100 Continue\r\n\r\n"
REFUSE = b"HTTP/1.1 103 Hint\r\n\r\nHTTP/1.1 413 Final\r\nContent-Length: 2\r\n\r\nno"
SUCCESS = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"


@dataclass(frozen=True)
class Case:
    length: int | None
    limit: int
    size: int
    width: int
    expect: bool
    refuse: bool = False

    def oracle(self, port):
        fixed = self.length is not None
        if fixed and (self.length > self.limit or (self.expect and self.length == 0)):
            return b"", b"", "0 0 1 0"
        head = f"POST /echo HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n".encode()
        if self.expect:
            head += b"Expect: 100-continue\r\n"
        head += (f"Content-Length: {self.length}" if fixed else "Transfer-Encoding: chunked").encode()
        head += b"\r\n\r\n"
        if self.refuse:
            return head, b"", "413 0 0 2"

        bound = self.length if fixed else self.limit
        content = bytes((97 + i) % 256 for i in range(min(bound, self.size)))
        success = self.size >= bound if fixed else self.size <= bound and (self.size > 0 or not self.expect)
        consumed = len(content) + int(not fixed and self.size > bound)
        report = f"200 {consumed} 1 2" if success else f"0 {consumed} 0 0"
        if fixed:
            return head, content, report
        chunks = []
        for start in range(0, len(content), self.width):
            part = content[start:start + self.width]
            chunks.append(f"{len(part):x}\r\n".encode() + part + b"\r\n")
        if success:
            chunks.append(b"0\r\n\r\n")
        return head, b"".join(chunks), report


def schedules():
    for expect in (False, True):
        for width in (1, 17, 257):
            for length in (None, 2):
                for size in (0, 1, 2, 4):
                    yield Case(length, 2, size, width, expect)
                if expect:
                    yield Case(length, 2, 4, width, True, True)
            yield Case(None, 257, 257, width, expect)
        yield Case(3, 2, 4, 1, expect)
        yield Case(0, 0, 4, 1, expect)
        yield Case(None, 0, 1, 1, expect)
    yield Case(None, 0, 0, 1, False)


def receive(peer, data):
    at = 0
    while at < len(data):
        part = peer.recv(len(data) - at)
        if not part or data[at:at + len(part)] != part:
            raise ValueError(f"request differs at block starting at {at}, got {part[:40]!r}")
        at += len(part)


def observe(command, case):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(8)
        port = listener.getsockname()[1]
        head, body, expected = case.oracle(port)
        args = [str(port), "-" if case.length is None else str(case.length),
                str(case.limit), str(case.size), str(case.width), str(int(case.expect))]
        with subprocess.Popen([*command, *args], stdout=subprocess.PIPE) as proc:
            try:
                with listener.accept()[0] as peer:
                    peer.settimeout(8)
                    receive(peer, head)
                    if head and case.expect:
                        peer.sendall(REFUSE if case.refuse else GRANT)
                    receive(peer, body)
                    if expected.startswith("200 "):
                        peer.sendall(SUCCESS)
                    if peer.recv(1):
                        raise ValueError("extra output after expected request")
                data, _ = proc.communicate(timeout=8)
                if proc.returncode or data != (expected + "\n").encode():
                    raise ValueError(f"expected {expected!r}, got {data[:100]!r}, exit {proc.returncode}")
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
    print(f"Passed {check(parser.parse_args().command)} source schedules.")
