"""Observe error precedence and ownership at both ends of a client switch."""
import argparse
from dataclasses import dataclass
import subprocess

REQUESTS = {
    "connect": b"CONNECT origin.test:443 HTTP/1.1\r\nHost: origin.test:443\r\n\r\n",
    "upgrade": (b"GET /chat HTTP/1.1\r\nHost: origin.test:443\r\n"
                b"Connection: Upgrade\r\nUpgrade: chat/Ab\r\n\r\n"),
}
GRANTS = {
    "connect": b"HTTP/1.1 200 OK\r\n\r\n",
    "upgrade": b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat/Ab\r\n\r\n",
}
HINT = b"HTTP/1.1 103 Early Hints\r\n\r\n"
REFUSED = b"HTTP/1.1 403 Forbidden\r\n\r\n"


@dataclass(frozen=True)
class Case:
    op: str
    width: int
    cut: int | None
    reply: bytes
    expected: str

    def row(self):
        cut = "-" if self.cut is None else str(self.cut)
        return f"{self.op} {self.width} {cut} {self.reply.hex() or '-'}\n"


def schedules():
    for op, request in REQUESTS.items():
        for width in (1, 8192):
            # Preload a valid reply even when the request cannot finish.
            for cut in range(len(request)):
                yield Case(op, width, cut, GRANTS[op], "write")
            # The scripted transport resets if asked for one more byte.
            prefixes = set()
            for interim in (b"", HINT):
                for final, outcome in ((GRANTS[op], "switched"), (REFUSED, "refused")):
                    reply = interim + final
                    for i in range(len(reply)):
                        if reply[:i] not in prefixes:
                            prefixes.add(reply[:i])
                            yield Case(op, width, None, reply[:i], "read")
                    yield Case(op, width, None, reply, outcome)


def observe(case, line):
    outcome, fetched, before, after, sent = line.split()
    expected = (case.expected, 0 if case.cut is not None else len(case.reply),
                int(case.expected != "switched"), 1)
    actual = (outcome, int(fetched), int(before), int(after))
    if actual != expected:
        raise ValueError(f"expected {expected}, got {actual}")
    wire = bytes.fromhex(sent) if sent != "-" else b""
    if wire != REQUESTS[case.op][:case.cut]:
        raise ValueError("wrong request prefix")


def check(command, cases=None):
    cases = list(schedules() if cases is None else cases)
    result = subprocess.run(command, input="".join(case.row() for case in cases).encode("ascii"),
                            stdout=subprocess.PIPE, timeout=90, check=True)
    rows = result.stdout.decode("ascii").splitlines()
    if len(rows) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(rows)}")
    for case, line in zip(cases, rows, strict=True):
        try:
            observe(case, line)
        except ValueError as error:
            raise ValueError(f"{case.op} width={case.width} cut={case.cut} "
                             f"reply={len(case.reply)} {error}") from error
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} switch failure schedules.")
