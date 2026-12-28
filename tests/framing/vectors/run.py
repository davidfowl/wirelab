"""Ask our servers what `body_len` of vigil/models/framing.vigil decides (#355).

    python -m tests.framing.vectors.run VECTORS [server ...]

The file is the output of `vigil vectors --fn body_len`. Each head goes on a
connection of its own, followed by exactly as many bytes as the scenario
expects. The servers of tests/framing/marks repeat the body they saw. For -1 the
server must answer 400. Then every expected value is altered in turn, and each
altered vector must fail."""
from pathlib import Path
import json
import socket
import sys

from tests.framing.marks.run import SERVERS, serve


def answer(port, head, expected):
    """The length of the body that the handler saw, -1 for a 400, or None."""
    body = b"b" * max(expected, 0)
    try:
        with socket.create_connection(("127.0.0.1", port), 5) as peer, peer.makefile("rb") as reply:
            peer.settimeout(2)
            peer.sendall(head + body)
            status = reply.readline().split(b" ")[1:2]
            if status == [b"400"]:
                return -1
            if status != [b"200"]:
                return None
            length = 0
            while (line := reply.readline()) not in (b"\r\n", b""):
                name, _, value = line.partition(b":")
                if name.lower() == b"content-length":
                    length = int(value)
            seen = reply.read(length).split(b" ", 3)[3]
            return len(seen) if seen == body[:len(seen)] else None
    except (OSError, IndexError, ValueError):
        return None


def main(path, names):
    vectors = [(item["in"][0].encode(), item["out"]) for item in map(json.loads, Path(path).read_text().splitlines())
               if item["fn"] == "body_len"]
    if not vectors:
        raise SystemExit(f"{path} has no vectors for body_len")
    failures = 0
    for name in names or SERVERS:
        child, port = serve(name, SERVERS[name])
        try:
            for head, expected in vectors:
                got = answer(port, head, expected)
                if got != expected:
                    failures += 1
                    print(f"FAIL {name}: {head!r}: expected {expected}, got {got}")
                altered = expected + 1
                if answer(port, head, altered) == altered:
                    failures += 1
                    print(f"FAIL {name}: {head!r}: the altered value {altered} passed")
        finally:
            child.kill()
            child.wait()
        print(f"{name}: {len(vectors)} vectors, and {len(vectors)} altered ones")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
