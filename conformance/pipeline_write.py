"""Check the byte prefix and client ownership at every failed pipeline write."""
import argparse
from dataclasses import dataclass
import subprocess

HEAD = b"HEAD /1 HTTP/1.1\r\nHost: test\r\n\r\n"
GET = b"GET /2 HTTP/1.1\r\nHost: test\r\n\r\n"
BATCH = HEAD + GET
REPLIES = b"HTTP/1.1 204 No Content\r\n\r\n" * 2


@dataclass(frozen=True)
class Case:
    width: int
    cut: int | None

    def row(self):
        cut = "-" if self.cut is None else self.cut
        return f"{self.width} {cut} {REPLIES.hex()}\n"


def schedules():
    for width in range(1, len(BATCH) + 1):
        yield Case(width, None)
    for cut in range(len(BATCH)):
        for width in (1, len(BATCH)):
            yield Case(width, cut)


def observe(case, line):
    ok, ready, delivered, fetched, writes = line.split()
    actual = (ok, ready, delivered, fetched)
    expected = ("1", "1", "2", str(len(REPLIES))) if case.cut is None else ("0", "0", "0", "0")
    if actual != expected:
        raise ValueError(f"expected {expected}, got {actual}")
    sent = bytes.fromhex(writes) if writes != "-" else b""
    if sent != BATCH[:case.cut]:
        raise ValueError(f"incorrect wire prefix, got {len(sent)} bytes")


def check(command):
    cases = list(schedules())
    data = "".join(case.row() for case in cases)
    result = subprocess.run(command, input=data.encode(), stdout=subprocess.PIPE, check=True, timeout=90)
    lines = result.stdout.decode("ascii").splitlines()
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(lines)}")
    for case, line in zip(cases, lines, strict=True):
        try:
            observe(case, line)
        except ValueError as error:
            raise ValueError(f"width={case.width} cut={case.cut} {error}") from error
    return len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} pipeline write schedules.")
