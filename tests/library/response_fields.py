"""Exercise response field width and name policy through the actual handler API."""
import argparse
from collections import Counter
import io
import socket

from tests.interop import server
from tests.library.consumers import request, response
from tests.library.handlers import APPS, TIMEOUT
from tests.library.response_limits import check_head

# The profile counts colon and space inside 8192 and CRLF separately.
PAIR = 8192 - len(b": ")
RESERVED = ("Host", "Expect", "Connection", "Content-Length", "Transfer-Encoding", "TE",
            "Trailer", "Upgrade", "Keep-Alive", "Proxy-Connection", "Date")
NEXT = request(b"GET", b"/200")


def pairs(all_splits):
    # Cover the two extreme splits and either side of equal allocation.
    names = {0, 1, 2, 5, 16, 127, 255, 256, PAIR // 2 - 1, PAIR // 2, PAIR // 2 + 1,
             PAIR - 2, PAIR - 1, PAIR, PAIR + 1}
    for total in (PAIR - 1, PAIR, PAIR + 1):
        for n in range(total + 1) if all_splits and total == PAIR else sorted(names):
            if n <= total:
                yield n, total - n


def cases(all_splits):
    for n, v in pairs(all_splits):
        target = b"/pair/%04d/%04d" % (n, v)
        expected = (b"N" * n, b"v" * v) if n and n + v <= PAIR else None
        yield target, expected
    for field in RESERVED:
        # Every spelling and its extension-name neighbor go through the
        # same public writer. A substring check would reject the neighbor too.
        for name in (field.lower(), field.upper(), field[0].lower() + field[1:].upper()):
            raw = name.encode("ascii")
            yield b"/name/" + raw, None
            yield b"/name/X-" + raw, (b"X-" + raw, b"x")


def exchange(address, target, expected):
    with socket.create_connection(address, timeout=TIMEOUT) as sock, sock.makefile("rb") as reader:
        sock.sendall(request(b"GET", target) + NEXT)
        raw = reader.read()
    if expected is None:
        assert check_head(raw, 500, True, []) == b""
        return
    name, value = expected
    line = name + b": " + value + b"\r\n"
    rest = check_head(raw, 200, False, [], size=0, extra=(line,))
    successor = io.BytesIO(rest)
    fields = response(successor, 200, b"abc")
    assert fields.get_all("X-Test") == ["planned"] and not successor.read()


def check(language, all_splits):
    command, port = APPS[language]
    counts = Counter()
    with server(command + [str(port)], port):
        for target, expected in cases(all_splits):
            try:
                exchange(("127.0.0.1", port), target, expected)
            except Exception as error:
                raise RuntimeError((language, target)) from error
            counts[expected is not None] += 1
    print(language, counts[True], "exact field lines with successors,", counts[False], "rejections", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for wire assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="*")
    parser.add_argument("--all-splits", action="store_true", help="every name/value split at the exact limit")
    args = parser.parse_args()
    for name in args.languages or ("csharp", "blood", "rattle"):
        check(name, args.all_splits)
