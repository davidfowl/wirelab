"""Observe streaming delivery, framing completion and reuse independently."""
import argparse
from dataclasses import dataclass
import subprocess


@dataclass(frozen=True)
class Example:
    name: str
    status: int
    fields: bytes
    # Alternating framing and payload pieces. Generate offsets by construction,
    # without using any implementation's length parser or chunk decoder.
    pieces: tuple[bytes, ...] = ()
    method: str = "GET"
    trailers: int = 0
    closing: bool = False
    eof: bool = False
    hint: bool = False

    def build(self):
        data = b"HTTP/1.1 103 Early Hints\r\nX-Hint: interim\r\n\r\n" if self.hint else b""
        data += f"HTTP/1.1 {self.status} Result\r\n".encode() + self.fields + b"\r\n"
        marks = []
        for index, part in enumerate(self.pieces):
            if index % 2:
                marks.extend(range(len(data), len(data) + len(part)))
            data += part
        return data, marks


FIXED = b"Content-Length: 5\r\n"
CHUNKS = b"Transfer-Encoding: chunked\r\n"
DATA = b"a\x00\xff\r\n"
TRAILER = b"0\r\nX-End: ok\r\n\r\n"
EXAMPLES = (
    Example("fixed", 200, FIXED, (b"", DATA)),
    Example("error-status", 404, FIXED + b"Connection: close\r\n", (b"", DATA), closing=True),
    Example("chunked", 200, CHUNKS, (b"2;x=y\r\n", DATA[:2], b"\r\n3\r\n", DATA[2:], b"\r\n" + TRAILER),
            trailers=1, hint=True),
    Example("reset", 205, CHUNKS, (TRAILER,), trailers=1),
    Example("head", 200, FIXED, method="HEAD", hint=True),
    Example("no-content", 204, b""),
    Example("not-modified", 304, FIXED),
    Example("eof", 200, b"", (b"", DATA), eof=True),
)


def row(name, method, width, data, end, status, payload, trailers, first, fetched, ready, observed):
    label = f"{name} bytes={len(data)} width={width} end={end}"
    line = f"{method} {width} {data.hex() or '-'} {end}"
    expected = (f"{status} {payload.hex() or '-'} {trailers} {first} {fetched} "
                f"{'ready' if ready else 'refused'} {observed}")
    return label, line, expected


def schedules():
    for case in EXAMPLES:
        wire, marks = case.build()
        for cut in range(len(wire) + 1):
            payload = bytes(wire[i] for i in marks if i < cut)
            for width in sorted({1, cut or 1}):
                first = min(cut, (marks[0] // width + 1) * width) if payload else 0
                for end in ("fin", "error"):
                    framed = not case.eof and cut == len(wire)
                    complete = framed or (case.eof and cut >= marks[0] and end == "fin")
                    yield row(case.name, case.method, width, wire[:cut], end,
                              case.status if complete else "failed", payload,
                              case.trailers if complete else 0, first, cut,
                              framed and not case.closing, "unread" if framed else end)
        if marks:
            for width in (1, len(wire)):
                first = marks[0] + 1 if width == 1 else len(wire)
                yield row(case.name, case.method, width, wire, "sink", "failed",
                          b"", 0, first, first, False, "unread")
        if not case.eof:
            # A suffix fetched with the head cannot belong to a later request.
            extra = wire + b"H"
            for width in range(1, len(extra) + 1):
                fetched = min(len(extra), ((len(wire) + width - 1) // width) * width)
                first = min(len(extra), (marks[0] // width + 1) * width) if marks else 0
                yield row(case.name + ".extra", case.method, width, extra, "fin", case.status,
                          bytes(wire[i] for i in marks), case.trailers, first, fetched,
                          not case.closing and fetched == len(wire), "unread")

    # A 205 with content must fail before the destination sees any bytes.
    # A bad trailer can only be detected *after* prior chunks were delivered.
    for name, status, fields, content, prefix in (
        ("reset-fixed", 205, FIXED, DATA, b""),
        ("reset-chunked", 205, CHUNKS, b"5\r\n" + DATA + b"\r\n" + TRAILER, b""),
        ("reset-eof", 205, b"", DATA, b""),
        ("late-trailer", 200, CHUNKS, b"5\r\n" + DATA + b"\r\n0\r\nContent-Length: 0\r\n\r\n", DATA),
        ("late-chunk", 200, CHUNKS, b"5\r\n" + DATA + b"X\r\n", DATA),
    ):
        data = f"HTTP/1.1 {status} Result\r\n".encode() + fields + b"\r\n" + content
        yield row(name, "GET", len(data), data, "fin", "failed", prefix,
                  0, len(data) if prefix else 0, len(data), False, "unread")


def check(command):
    cases = list(schedules())
    data = "".join(line + "\n" for _, line, _ in cases)
    result = subprocess.run(command, input=data.encode("ascii"), stdout=subprocess.PIPE, check=True, timeout=90)
    lines = result.stdout.decode("ascii").splitlines()
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(lines)}")
    for (label, _, expected), actual in zip(cases, lines, strict=True):
        if actual != expected:
            raise ValueError(f"{label}: expected {expected}, got {actual}")
    return len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} download schedules.")
