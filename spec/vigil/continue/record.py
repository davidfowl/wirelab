"""Record the existing paired pipeline probe at its send and read boundaries."""
from filecmp import cmp
from pathlib import Path
import socket
import sys

from conformance import continue_pipeline as probe
from tests.library.separation import EXAMPLES, FIXTURES, server


class Observer:
    def __init__(self, send, reader):
        self.sendall = send
        self.reader = reader
        self.writes = []
        self.marks = []
        self.status = None
        self.payload = bytearray()

    def send(self, part):
        self.sendall(part)
        self.writes.append(part)
        # One successful write can span both marks. Use byte order in that
        # case, without claiming two socket calls or two reads by the server.
        if "body" not in self.marks:
            _, boundary, remainder = b"".join(self.writes).partition(b"\r\n\r\n")
            if boundary and "head" not in self.marks:
                self.marks.append("head")
            if remainder:
                self.marks.append("body")

    def readline(self, limit):
        data = self.reader.readline(limit)
        if self.status is None:
            self.status = data
        elif data == b"\r\n":
            # A status line alone is insufficient. The probe validates
            # fields and rejects framing on the interim response.
            if self.status.startswith(b"HTTP/1.1 100 "):
                self.marks.append("grant")
            self.status = None
        return data

    def read(self, size):
        data = self.reader.read(size)
        if "echo" not in self.marks:
            self.payload.extend(data)
            if self.payload == probe.PAYLOAD:
                self.marks.append("echo")
        return data


def observe(send, reader, head, writes, application):
    observer = Observer(send, reader)
    # Commit no trace until the exact echo, application-specific successor
    # and EOF have all passed. Capture actual writes even if the probe moves.
    probe.exchange(observer.send, observer, head, writes, probe.SUCCESSORS[application])
    expected = ([head] if head else []) + list(writes)
    if observer.writes != expected:
        raise ValueError("write boundaries differ from schedule")
    return observer.marks


def record(language, application):
    if application == "fixture":
        command, port = FIXTURES[language]
    else:
        command, port = EXAMPLES[language]
        command = [*command, str(port)]
    if language == "rattle":
        binary = Path(command[0])
        name = "wire" if application == "fixture" else "hello"
        if binary.name != name or not cmp(binary, binary.with_suffix(".verdict"), shallow=False):
            raise ValueError(f"use native Rattle {name} with matching verdict")
    with server(command, port):
        for label, head, writes in probe.schedules():
            # Pick the contract from the request before considering any marks.
            scenario = 1 if head else 2
            with (socket.create_connection(("127.0.0.1", port), probe.run.TIMEOUT) as peer,
                  peer.makefile("rb") as reader):
                marks = observe(peer.sendall, reader, head, writes, application)
            yield f'trace "{language} {application} {label}"'
            yield f"  from scenario {scenario} seed 0"
            yield "  expect holds"
            for index, mark in enumerate(marks):
                yield f"  {mark}(1) {index}"


def main(path):
    lines = []
    for language in ("csharp", "blood", "rattle"):
        for application in ("fixture", "hello"):
            lines.extend(record(language, application))
    with path.open("x") as out:
        out.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
