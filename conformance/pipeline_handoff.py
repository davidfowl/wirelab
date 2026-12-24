"""Check the transfer from two ordinary requests to CONNECT or Upgrade."""
import argparse
from dataclasses import dataclass
import subprocess

if __package__:
    from . import handoff, pipeline
else:
    import handoff
    import pipeline

AUTHORITY = b" HTTP/1.1\r\nHost: origin.test:443\r\n\r\n"
REQUESTS = b"HEAD /1" + AUTHORITY + b"GET /2" + AUTHORITY
FIRST = handoff.HINT + pipeline.HEAD
BATCH = FIRST + handoff.HINT + pipeline.GET


@dataclass(frozen=True)
class Case:
    name: str
    method: str
    width: int
    data: bytes
    delivered: int
    complete: bool
    ready: bool
    status: str
    fetched: int


def schedules():
    for method, status, start in (
        ("connect", "200", handoff.OK),
        ("upgrade", "101", handoff.SWITCH + handoff.OPTION + handoff.SELECT),
    ):
        head = handoff.HINT + start + b"\r\n"
        channel = head + handoff.OPAQUE
        # Align the end of the batch with an actual read boundary. The
        # switching response can then share a read with any opaque prefix.
        for width in range(1, len(channel) + 1):
            pad = b"X-Pad: " + b"x" * (-(len(BATCH) + len(b"X-Pad: \r\n")) % width) + b"\r\n"
            batch = BATCH.replace(b"Content-Length:", pad + b"Content-Length:", 1)
            if len(batch) % width:
                raise ValueError("misaligned batch")
            fetched = min(len(channel), ((len(head) + width - 1) // width) * width)
            yield Case("aligned", method, width, batch + channel, 2, True, True,
                       status, len(batch) + fetched)
        # Identical bytes, different final read window. No switch request
        # may be emitted if even the first byte arrived with the batch.
        for excess in range(1, len(channel) + 1):
            width = len(BATCH) + excess
            yield Case("surplus", method, width, BATCH + channel, 2, True, False, "blocked", width)
        for cut in range(len(BATCH)):
            yield Case("batch-eof", method, len(BATCH), BATCH[:cut], int(cut >= len(FIRST)),
                       False, False, "blocked", cut)
        for cut in range(len(head)):
            yield Case("switch-eof", method, len(BATCH), BATCH + head[:cut], 2, True,
                       True, "failed", len(BATCH) + cut)
        for name, image, count in [
            ("short", pipeline.CLOSING, 1),
            ("closing", FIRST + pipeline.CLOSING, 2),
            ("eof-delimited", FIRST + handoff.OK + b"\r\nabc", 2),
        ]:
            yield Case(name, method, len(image), image, count, count == 2, False, "blocked", len(image))


def observe(case, line):
    count, ok, ready, status, fetched, body, sent = line.split()
    expected = (str(case.delivered), str(int(case.complete)), str(int(case.ready)), case.status,
                str(case.fetched), handoff.OPAQUE.hex() if case.status in ("101", "200") else "-")
    actual = count, ok, ready, status, fetched, body
    if actual != expected:
        raise ValueError(f"expected {expected}, got {actual}")
    writes = bytes.fromhex(sent)
    if not writes.startswith(REQUESTS):
        raise ValueError("missing or altered batch")
    suffix = writes[len(REQUESTS):]
    if case.ready:
        handoff.request(case.method, suffix, case.status != "failed")
    elif suffix:
        raise ValueError("unexpected write after retirement")


def check(command):
    cases = list(schedules())
    data = "".join(f"batch-{c.method} {c.width} {c.data.hex() or '-'}\n" for c in cases)
    result = subprocess.run(command, input=data.encode(), stdout=subprocess.PIPE, check=True, timeout=90)
    lines = result.stdout.decode("ascii").splitlines()
    if len(lines) != len(cases):
        raise ValueError(f"expected {len(cases)} observations, got {len(lines)}")
    for case, line in zip(cases, lines, strict=True):
        try:
            observe(case, line)
        except ValueError as error:
            raise ValueError(f"{case.method} {case.name} width={case.width} input={len(case.data)} {error}") from error
    return len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="+")
    print(f"Passed {check(parser.parse_args().command)} pipeline handoff schedules.")
