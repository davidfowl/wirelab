"""Check finite endpoint exchanges and summarize owned byte-vector capacity."""
import argparse
import csv
import hashlib
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import time

from bench.library import date
from tests.library.consumers import response
from bench.representations.once.run import HELLO, request
from .capacity_build import BUILDS

TRACE = b"X-Trace: one\r\n"
PAIR = TRACE + b"x-trace: two\r\n"
PAD = b"x" * 4096
NOTE = b"X-Note: end\r\n"
# Extra fields, expected selected lengths, trailer lines or None for fixed framing.
CASES = {
    "small": (b"", (), None),
    "unused": (b"X-Pad: " + PAD + b"\r\n", (), None),
    "long_name": (b"X-" + b"n" * 510 + b": v\r\n", (), None),
    "absent": (b"", (), None),
    "one": (TRACE, (3,), None),
    "wide": (b"X-Trace: " + PAD + b"\r\n", (4096,), None),
    "repeated": (PAIR, (3, 3), None),
    "empty_end": (PAIR, (3, 3), b""),
    "note": (PAIR, (3, 3), NOTE),
    "wide_end": (PAIR, (3, 3), b"X-Pad: " + PAD + b"\r\n" + NOTE),
}
WIDTHS = (8192, 64, 1)
COLUMNS = ("engine case width build head_copied head_capacity name_inline long_capacity "
           "selected_capacity body_capacity chunk_capacity moved_capacity "
           "end_copied end_capacity trailer_capacity fixed_descriptor signature").split()


def packet(case):
    fields, selected, trailers = CASES[case]
    close = b"Connection: close\r\n"
    if case in ("small", "unused", "long_name"):
        return request(b"GET", b"/", fields + close), HELLO
    path = b"/echo" if len(selected) == 2 else b"/single" if selected else b"/optional"
    if trailers is None:
        fields += b"Content-Length: 3\r\n"
        payload = b"abc"
    else:
        fields += b"Transfer-Encoding: chunked\r\nTrailer: X-Pad, X-Note\r\n"
        payload = b"3\r\nabc\r\n0\r\n" + trailers + b"\r\n"
    return request(b"POST", path, fields + close) + payload, b"abc"


def decode(case, build, width, text):
    image, body = packet(case)
    _, selected, trailers = CASES[case]
    events = iter(text.splitlines())

    def event(tag, expected=None):
        raw = next(events, "").split()
        if len(raw) != 3 or raw[0] != tag:
            raise ValueError(f"expected {tag}, saw {raw}")
        length, capacity = map(int, raw[1:])
        if min(length, capacity) < 0 or (expected is not None and length != expected):
            raise ValueError(raw)
        return length, capacity

    def owned(tag, size):
        _, cap = event(tag, size)
        if cap < size:
            raise ValueError(f"{tag} capacity below length")
        return cap

    def section(lines, initial=0):
        copied, cap, short, long = 0, initial, 0, 0
        for line in lines:
            size, current = event("line")
            if size not in (0, len(line)) or current < max(size, cap):
                raise ValueError("unexpected line size or capacity")
            if (build != "storage" or width == 1) and size != len(line):
                raise ValueError("missing owned line")
            if build == "storage" and width == 8192 and size:
                raise ValueError("complete line copied")
            copied += size
            cap = current
        if build == "storage":
            short, long = event("name", 32)
            longest = max((len(line.split(b":", 1)[0]) for line in lines), default=0)
            if (longest <= short and long) or (longest > short and long < longest):
                raise ValueError("unexpected name capacity")
        if event("line", 0)[1] != cap:
            raise ValueError("capacity changed at terminator")
        return copied, cap, short, long

    descriptor = event("descriptor", len(HELLO))[1] if build == "fragments" else 0
    if build == "fragments" and descriptor <= len(HELLO):
        raise ValueError("missing fixed descriptor")
    lines = image.split(b"\r\n\r\n", 1)[0].split(b"\r\n")[1:]
    copied, head, short, long = section(lines)
    values = sum(owned("slot", size) for size in selected)
    chunk = moved = end_copy = end = retained = 0
    if trailers is not None:
        first = event("chunk", 3)[1]
        chunk = event("chunk", 0)[1]
        if first < 1 or chunk < first:
            raise ValueError("missing chunk scratch")
        if build == "lifetime":
            moved = event("move", 1)[1]
            if moved != chunk:
                raise ValueError("mismatched transfer")
        end_copy, end, _, _ = section(trailers.split(b"\r\n")[:-1], moved)
    payload = owned("body", len(body)) if body != HELLO else 0
    if trailers:
        retained = sum(owned("trailer", len(line.split(b": ", 1)[1]))
                       for line in trailers.split(b"\r\n")[:-1])
    if next(events, None) is not None:
        raise ValueError("unexpected trailing events")
    return copied, head, short, long, values, payload, chunk, moved, end_copy, end, retained, descriptor


def measure(root, compat):
    engine = "rust" if compat else "native"
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(COLUMNS)
    for case in CASES:
        image, body = packet(case)
        signature = None
        for width in WIDTHS:
            for build in BUILDS:
                start = int(time.time())
                result = subprocess.run([root / build / engine, str(width)], input=image,
                                        capture_output=True, check=True, timeout=15)
                reader = BytesIO(result.stdout)
                fields = response(reader, 200, body)
                if reader.read() or fields.get_all("Connection") != ["close"]:
                    raise ValueError("expected final reply")
                if fields.get_all("X-Observed-Note", []) != (["yes"] if case in ("note", "wide_end") else []):
                    raise ValueError("unexpected trailer observation")
                [stamp] = fields.get_all("Date")
                if not any(date(t) == stamp.encode("ascii") for t in range(start - 1, int(time.time()) + 1)):
                    raise ValueError("unexpected date")
                normalized = result.stdout.replace(stamp.encode("ascii"), b"<date>", 1)
                sig = hashlib.sha256(normalized).hexdigest()[:16]
                if signature is not None and sig != signature:
                    raise ValueError("reply changed")
                signature = sig
                writer.writerow([engine, case, width, build, *decode(case, build, width,
                                 result.stderr.decode("ascii")), sig])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--compat", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    measure(args.root.resolve(), args.compat)
