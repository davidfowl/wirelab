"""Check an HTTP/1.1 client's transfer of a scripted transport to a new owner."""
import argparse
import subprocess

if __package__:
    from . import upgrade_fields
else:
    import upgrade_fields

HINT = b"HTTP/1.1 103 Early Hints\r\nX-Interim: 1\r\n\r\n"
SWITCH = b"HTTP/1.1 101 Switching Protocols\r\n"
OPTION = b"Connection: keep-alive, UpGrAdE\r\n"
SELECT = b"Upgrade: ChAt/Ab\r\n"
OK = b"HTTP/1.1 200 OK\r\n"
OPAQUE = b"\x00\xffHTTP/1.1 204 No Content\r\n\r\n\x80"
WRITE = b"\x00\xff"


def status_cases():
    # RFC 9110 §§9.3.6, 15.2 and 15.2.2. Even an unassigned 2xx
    # establishes a tunnel. A 101 ends interim processing for both intents.
    for code in range(100, 600):
        for method in ("connect", "upgrade"):
            tunnel = method == "connect"
            head = f"HTTP/1.1 {code} Status\r\n".encode()
            if code == 101 or (code >= 200 and not tunnel):
                head += OPTION + SELECT
            head += b"\r\n"
            if code < 200 and code != 101:
                head += (OK if tunnel else SWITCH + OPTION + SELECT) + b"\r\n"
                final = 200 if tunnel else 101
            else:
                final = code
            granted = 200 <= final <= 299 if tunnel else final == 101
            data = head + OPAQUE
            yield (f"status.{method}.{code}", method, len(data), data, str(final) if granted else "failed",
                   len(data) if granted else None, OPAQUE if granted else b"")


def schedules():
    yield from boundary_cases()
    yield from status_cases()
    yield from field_cases()


def field_cases():
    for row in upgrade_fields.cases():
        for name, fields in row.placements(OPTION):
            head = SWITCH + fields + b"\r\n"
            data = head + OPAQUE
            for width in (1, len(data)):
                count = len(head) if width == 1 else len(data)
                ok = row.client == "101"
                yield (f"fields.{name} width={width}", "upgrade", width, data, row.client,
                       count if ok else None, OPAQUE if ok else b"")


def boundary_cases():
    # Each successful vector ends at the LF after the last field. Do not ask
    # the implementation under test to tell us where that point should be.
    for name, method, status, head in (
        ("tunnel", "connect", 200, OK + b"\r\n"),
        ("ignored-length", "connect", 201, HINT + b"HTTP/1.1 201 Created\r\n"
         b"Content-Length: 99\r\nTransfer-Encoding: chunked\r\n\r\n"),
        ("selected", "upgrade", 101, HINT + SWITCH + OPTION + SELECT + b"\r\n"),
        ("unversioned", "bare", 101, SWITCH + OPTION + b"Upgrade: CHAT\r\n\r\n"),
    ):
        data = head + OPAQUE
        for width in range(1, len(data) + 1):
            fetched = min(len(data), ((len(head) + width - 1) // width) * width)
            yield f"{name} width={width}", method, width, data, str(status), fetched, OPAQUE
        for cut in range(len(head)):
            yield f"{name} eof={cut}", method, 1, head[:cut], "failed", cut, b""
        yield f"{name} empty", method, len(head), head, str(status), len(head), b""

    # TLC Switch.discard reads the final CRLF and both opaque bytes together.
    data = OK + b"\r\n" + OPAQUE[:2]
    yield "switch.discard", "connect", len(data), data, "200", len(data), OPAQUE[:2]

    for name, method, head in (
        ("advertisement", "upgrade", OK + OPTION + SELECT),
        ("missing-option", "upgrade", SWITCH + SELECT),
        ("other-version", "upgrade", SWITCH + OPTION + b"Upgrade: chat/ab\r\n"),
        ("duplicate", "upgrade", SWITCH + OPTION + SELECT * 2),
        ("extra-layer", "upgrade", SWITCH + OPTION + SELECT + b"Upgrade: other\r\n"),
        ("missing-version", "upgrade", SWITCH + OPTION + b"Upgrade: chat\r\n"),
        ("extra-version", "bare", SWITCH + OPTION + SELECT),
        ("framed-101", "upgrade", SWITCH + OPTION + SELECT + b"Content-Length: 0\r\n"),
        ("not-a-tunnel", "connect", SWITCH + OPTION + SELECT),
        ("refused", "connect", b"HTTP/1.1 403 Forbidden\r\n"),
        ("budget", "connect", HINT * 2 + OK),
        ("close", "connect", OK + b"Connection: close\r\n"),
    ):
        data = head + b"\r\n" + OPAQUE
        for width in (1, len(data)):
            # Refusal can happen before the last byte of the supplied head.
            yield f"{name} width={width}", method, width, data, "failed", None, b""


def request(method, sent, switched):
    head, separator, after = sent.partition(b"\r\n\r\n")
    if not separator or after != (WRITE if switched else b""):
        raise ValueError("unexpected bytes after the request")
    start, *fields = head.split(b"\r\n")
    target = b"CONNECT origin.test:443" if method == "connect" else b"GET /chat"
    if start != target + b" HTTP/1.1":
        raise ValueError("unexpected request line")
    expected = {b"host": b"origin.test:443"}
    if method != "connect":
        expected[b"connection"] = b"upgrade"
        expected[b"upgrade"] = b"chat" if method == "bare" else b"chat/Ab"
    for line in fields:
        key, colon, value = line.partition(b":")
        key, value = key.lower(), value.strip(b" \t")
        if key == b"connection":
            value = value.lower()
        if not colon or expected.pop(key, None) != value:
            raise ValueError("unexpected request field")
    if expected:
        raise ValueError("missing request field")


def observe(case, line):
    label, method, width, data, status, fetched, expected = case
    try:
        actual, count, payload, writes = line.split()
        if actual != status:
            raise ValueError(f"expected {status}, got {actual}")
        if not 0 <= int(count) <= len(data) or (fetched is not None and int(count) != fetched):
            raise ValueError(f"unexpected read count {count}, expected {fetched}")
        if payload != (expected.hex() or "-"):
            raise ValueError(f"expected {len(expected)} opaque bytes, got {payload[:80]}")
        request(method.removeprefix("compat-"), bytes.fromhex(writes), status != "failed")
    except ValueError as error:
        raise ValueError(f"{label}: {error}") from error


def check(command, cases=None):
    cases = list(schedules() if cases is None else cases)
    if not cases:
        raise ValueError("no handoff cases")
    data = "".join(f"{op} {width} {image.hex() or '-'}\n" for _, op, width, image, *_ in cases)
    result = subprocess.run(command, input=data.encode(), stdout=subprocess.PIPE, check=True, timeout=60)
    lines = result.stdout.decode("ascii").splitlines()
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(lines)}")
    for case, line in zip(cases, lines, strict=True):
        observe(case, line)
    return len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} client handoff schedules.")
