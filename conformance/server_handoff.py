"""Observe the server's transition from HTTP to a borrowed application channel."""
import argparse
from dataclasses import dataclass
from itertools import product
import subprocess

if __package__:
    from . import upgrade_fields
else:
    import upgrade_fields

TUNNEL = b"CONNECT origin.test:443 HTTP/1.1\r\n"
GET = b"GET /chat HTTP/1.1\r\n"
HOST = b"Host: origin.test:443\r\n"
NOMINATE = b"Connection: keep-alive, Upgrade\r\n"
OFFER = b"Upgrade: ChAt/Ab\r\n"
OFFERED = GET + HOST + NOMINATE + OFFER
PAYLOAD = b"GET /next HTTP/1.1\r\nHost: opaque\r\n\r\n\x00\xff\x80"
GREETING = b"\x00\xff"


@dataclass(frozen=True)
class Case:
    name: str
    mode: str
    width: int
    data: bytes
    status: int
    calls: int
    transfer: int = -1
    payload: bytes = b""
    interim: bool = False


def decisions():
    """Vary the request facts independently of the byte segmentation sweep."""
    for method, close, expect, framing, match, nominate, offer in product(
            ("CONNECT", "GET", "POST"), (0, 1), (0, 1), ("empty", "fixed", "chunks"), (0, 1), (0, 1), (0, 1)):
        tunnel = method == "CONNECT"
        head = TUNNEL if tunnel else f"{method} /chat HTTP/1.1\r\n".encode()
        head += HOST if match else b"Host: another.test:443\r\n"
        if nominate:
            head += NOMINATE
        if close:
            head += b"Connection: close\r\n"
        if offer:
            head += OFFER
        if expect:
            head += b"Expect: 100-continue\r\n"
        if framing == "fixed":
            head += b"Content-Length: 1\r\n"
            body = b"x"
        elif framing == "chunks":
            head += b"Transfer-Encoding: chunked\r\n"
            body = b"0\r\n\r\n"
        else:
            body = b""
        head += b"\r\n"
        name = f"gate.{method}.{close}.{expect}.{framing}.{match}.{nominate}.{offer}"
        # The tunnel is refused before dispatch. Ordinary requests can
        # still reach the application and receive its fallback 403.
        if tunnel:
            status = 400 if close or expect or body or not match else 200
        elif method == "GET" and nominate and offer and not (close or expect or body):
            status = 101
        else:
            status = 403
        switches = status in (101, 200)
        data = head + (PAYLOAD if switches else body)
        yield Case(name, "accept", len(data), data, status, int(status != 400),
                   len(data) if switches else -1, PAYLOAD if switches else b"",
                   bool(not tunnel and expect and body))


def schedules():
    for label, request, status in (
        ("connect", TUNNEL + HOST, 200),
        ("upgrade", OFFERED, 101),
        ("dual", TUNNEL + HOST + NOMINATE + OFFER, 200),
        ("mixed", GET + HOST + b"Upgrade: other,\r\n" + OFFER + NOMINATE, 101),
        ("zero", OFFERED + b"Content-Length: 0\r\n", 101),
    ):
        head = request + b"\r\n"
        data = head + PAYLOAD
        for width in range(1, len(data) + 1):
            fetched = min(len(data), ((len(head) + width - 1) // width) * width)
            yield Case(f"{label} width={width}", "accept", width, data, status, 1, fetched, PAYLOAD)
        for cut in range(len(head)):
            yield Case(f"{label} eof={cut}", "accept", 1, head[:cut], 400 if cut else 0, 0)
        yield Case(f"{label} empty", "accept", len(head), head, status, 1, len(head))
        for mode in ("write-error", "flush-error", "owner-error"):
            fetched = len(data) if mode == "owner-error" else -1
            yield Case(f"{label} {mode}", mode, len(data), data, status, 1, fetched)
        yield Case(f"{label} decline", "decline", 1, head, 403, 1)

    # CONNECT destination policy follows host and message validation.
    for label, request, status, calls in (
        ("authority", TUNNEL + b"Host: another.test:443\r\n", 400, 0),
        ("denied", TUNNEL.replace(b":443", b":444") + HOST, 403, 0),
        ("missing-host", TUNNEL.replace(b":443", b":444"), 400, 0),
        ("closing", TUNNEL + HOST + b"Connection: close\r\n", 400, 0),
        ("expect", TUNNEL + HOST + b"Expect: 100-continue\r\n", 400, 0),
        ("length", TUNNEL + HOST + b"Content-Length: 1\r\n", 400, 0),
        ("chunks", TUNNEL + HOST + b"Transfer-Encoding: chunked\r\n", 400, 0),
        ("advertisement", GET + HOST + OFFER, 403, 1),
        ("unselected", GET + HOST + NOMINATE, 403, 1),
        ("version", OFFERED.replace(b"/Ab", b"/ab"), 403, 1),
        ("malformed", OFFERED.replace(b"/Ab", b"/"), 400, 0),
        ("upgrade-close", OFFERED + b"Connection: close\r\n", 403, 1),
        ("upgrade-expect", OFFERED + b"Expect: 100-continue\r\n", 403, 1),
        ("other-method", OFFERED.replace(b"GET ", b"POST "), 403, 1),
    ):
        data = request + b"\r\n"
        for width in (1, len(data)):
            yield Case(f"{label} width={width}", "accept", width, data, status, calls)

    yield from decisions()
    yield from field_cases()


def field_cases():
    for row in upgrade_fields.cases():
        for name, fields in row.placements(NOMINATE):
            head = GET + HOST + fields + b"\r\n"
            ok = row.server == 101
            data = head + (PAYLOAD if ok else b"")
            for width in (1, len(data)):
                count = len(head) if width == 1 else len(data)
                yield Case(f"fields.{name} width={width}", "accept", width, data, row.server,
                           int(row.server != 400), count if ok else -1, PAYLOAD if ok else b"")


def observe(case, line):
    def require(ok, message):
        if not ok:
            raise ValueError(f"{case.name}: {message}")

    parts = line.split()
    require(len(parts) == 6, "expected six observations")
    calls, owners, fetched, committed = map(int, parts[:4])
    received, output = (b"" if x == "-" else bytes.fromhex(x) for x in parts[4:])
    require(calls == case.calls, "wrong HTTP handler count")
    require(owners == int(case.transfer >= 0), "wrong protocol owner count")
    require(fetched == case.transfer, "wrong input position at transfer")
    require(received == case.payload, "changed opaque input")
    if not owners:
        require(committed == 0, "a missing owner reported committed bytes")
    if not case.status or case.mode == "write-error":
        expected = b"" if not case.status else b"HTTP/1."
        require(output == expected, "unexpected output after EOF or partial write")
        return
    if case.interim:
        temporary = b"HTTP/1.1 100 Continue\r\n\r\n"
        require(output.startswith(temporary), "missing 100 Continue before ordinary dispatch")
        output = output[len(temporary):]
    raw, end, suffix = output.partition(b"\r\n\r\n")
    require(end, "missing head terminator")
    start, *lines = raw.split(b"\r\n")
    require(start.startswith(f"HTTP/1.1 {case.status} ".encode()), "wrong response status")
    fields = {}
    for field in lines:
        name, sep, value = field.partition(b":")
        name = name.lower()
        require(name and sep and name not in fields, "malformed or repeated field")
        fields[name] = value.strip(b" \t")
    if case.status in (101, 200):
        fields.pop(b"date", None)
        expected = {b"x-accept": b"yes"}
        if case.status == 101:
            expected.update({b"connection": b"Upgrade", b"upgrade": b"chat/Ab"})
        require(fields == expected, "unexpected switching fields or HTTP framing")
        if owners:
            require(committed == len(raw) + 4, "owner started before the exact head was flushed")
    else:
        require(fields.get(b"content-length") == b"0", "expected an empty refusal")
    require(suffix == (GREETING if owners and case.mode == "accept" else b""), "unexpected post-head output")


def check(command, cases=None):
    cases = list(schedules() if cases is None else cases)
    if not cases:
        raise ValueError("no server handoff cases")
    data = "".join(f"{c.mode} {c.width} {c.data.hex() or '-'}\n" for c in cases)
    result = subprocess.run(command, input=data.encode(), stdout=subprocess.PIPE, check=True, timeout=60)
    rows = result.stdout.decode("ascii").splitlines()
    if len(rows) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(rows)}")
    for case, row in zip(cases, rows, strict=True):
        observe(case, row)
    return len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} server handoff schedules.")
