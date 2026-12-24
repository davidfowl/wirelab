"""Observe ordered publication and reuse on a three-request HTTP/1.1 pipeline."""
import argparse
from dataclasses import dataclass
import socket
import subprocess

HINT = b"HTTP/1.1 103 Early Hints\r\nLink: </hint>\r\n\r\n"
HEAD = b"HTTP/1.1 200 OK\r\nContent-Length: 900\r\n\r\n"
GET = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2;x=y\r\nab\r\n0\r\nX-End: yes\r\n\r\n"
FINAL = b"HTTP/1.1 204 No Content\r\n\r\n"
CLOSING = b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n"
FIRST = b"200 0 0 0\n"
SECOND = b"200 2 195 1\n"
LAST = b"204 0 0 0\n"
FAILED = b"end 0 0\n"
TIMEOUT = 8


@dataclass(frozen=True)
class Case:
    name: str
    data: bytes
    output: bytes
    fin: bool = False
    reuse: bool = False
    stop: bool = False


def schedules():
    success = FIRST + SECOND + LAST + b"end 1 1\n"
    yield Case("coalesced", HEAD + GET + FINAL, success, reuse=True)
    yield Case("hints", HINT + HEAD + HINT + GET + HINT + FINAL, success, reuse=True)
    yield Case("close-last", HEAD + GET + CLOSING, FIRST + SECOND + LAST + b"end 1 0\n")
    yield Case("close-first", CLOSING, LAST + FAILED)
    yield Case("close-middle", HEAD + CLOSING, FIRST + LAST + FAILED)
    yield Case("stop", HEAD, FIRST + FAILED, stop=True)
    yield Case("switch", HEAD + b"HTTP/1.1 101 Switching Protocols\r\n\r\n", FIRST + FAILED)
    yield Case("too-many", HEAD + HINT + HINT, FIRST + FAILED)
    yield Case("eof-body", HEAD + b"HTTP/1.1 200 OK\r\n\r\nab", FIRST + b"200 2 195 0\n" + FAILED, fin=True)
    # Only complete messages can change the delivered prefix. Include cuts
    # inside HEAD metadata, chunk data, the trailer and the next status line.
    image = HEAD + GET + FINAL
    for cut in range(len(image)):
        prefix = FIRST if cut >= len(HEAD) else b""
        if cut >= len(HEAD + GET):
            prefix += SECOND
        yield Case(f"cut-{cut}", image[:cut], prefix + FAILED, fin=True)


def observe(command, case, split):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        host = f" HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode()
        batch = b"HEAD /1" + host + b"GET /2" + host + b"OPTIONS *" + host
        args = [*command, str(port), "stop" if case.stop else "read"]
        with subprocess.Popen(args, stdout=subprocess.PIPE) as proc:
            try:
                with listener.accept()[0] as peer, peer.makefile("rb") as reader:
                    peer.settimeout(TIMEOUT)
                    # No reply until all three requests arrive. A serial client stalls.
                    if reader.read(len(batch)) != batch:
                        raise ValueError("unexpected request batch")
                    step = 1 if split else max(1, len(case.data))
                    # The 101 status line alone is terminal for an ordinary
                    # client. Send its LF with the final CRLF so rejecting the
                    # line cannot race a separate write of the blank line.
                    end = len(case.data) - 3 if split and case.name == "switch" else len(case.data)
                    for start in range(0, end, step):
                        peer.sendall(case.data[start:start + step])
                    if end < len(case.data):
                        peer.sendall(case.data[end:])
                    if case.fin:
                        peer.shutdown(socket.SHUT_WR)
                    if case.reuse:
                        successor = b"GET /next" + host
                        if reader.read(len(successor)) != successor:
                            raise ValueError("missing successor")
                        peer.sendall(CLOSING)
                    if reader.read(1):
                        raise ValueError("unexpected request after batch")
                output, _ = proc.communicate(timeout=TIMEOUT)
                if proc.returncode or output != case.output:
                    raise ValueError(f"exit {proc.returncode}, expected {case.output!r}, got {output!r}")
            finally:
                if proc.poll() is None:
                    proc.kill()


def check(command):
    count = 0
    for case in schedules():
        for split in ([False] if case.name.startswith("cut-") else [False, True]):
            try:
                observe(command, case, split)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise ValueError(f"{case.name} bytewise={split} {error}") from error
            count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} pipeline schedules.")
