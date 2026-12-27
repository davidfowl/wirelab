"""Generate reproducible requests in the overlap with lean/Frame.lean."""
import ast
import random
import subprocess
import sys
from pathlib import Path


def cases():
    rng = random.Random(333)
    for i in range(128):
        method = rng.choice([b"GET", b"POST"])
        target = b"/" + bytes(rng.choices(b"abc012/-._~", k=rng.randrange(40)))
        size = rng.randrange(256) if i % 4 else 0
        length = b"Content-Length: %03d\r\n" % size if i % 4 else b""
        host = b"Host: localhost\r\n" if i % 13 else b""
        head = method + b" " + target + b" HTTP/1.1\r\n" + host + length + b"\r\n"
        wire = head + rng.randbytes(size) + b"GET / HTTP/1.1\r\n"
        yield wire
        yield wire[:rng.randrange(len(head) + size)]


def main():
    work = Path(sys.argv[1])
    result = (work / "chunk-report").read_text()
    wire, rows = ast.literal_eval(result.replace("true", "True").replace("false", "False"))
    if not wire or len(rows) != len(wire) + 1 or not rows[-1][1]:
        raise ValueError("incomplete Lean chunk stream report")
    (work / "chunk-wire").write_bytes(bytes(wire))
    (work / "chunk-expected").write_text(
        "".join(f"{int(done)} {bytes(data).hex()}\n" for data, done in rows))
    with (work / "cases").open("wb") as data, (work / "expected").open("wb") as expected:
        for wire in cases():
            data.write(b"%d\n" % len(wire) + wire)
            expected.write(subprocess.check_output([work / "frame"], input=wire))


if __name__ == "__main__":
    main()
