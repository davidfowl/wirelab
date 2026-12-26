"""Compare checked POST echoes with one or many chunks and a fixed-length control."""
import argparse
from functools import partial
import hashlib
from pathlib import Path
import socket
import time

from bench.representations.lifetime import report, run as schedule
from bench.representations.once import run

PORT = 19741
CASES = ("fixed3", "chunked3", "chunked4096", "chunks128", "split3", "mixed")
# Eight connections divide both the 16-connection warmup and measured rounds.
MIX = ("chunked3", "chunks128", "fixed3", "chunked4096",
       "split3", "chunked3", "chunked4096", "fixed3")


def packets(case):
    body = bytes(range(256)) * 16 if case in ("chunked4096", "chunks128") else b"abc"
    fields = b"X-Trace: one\r\nx-trace: two\r\n"
    if case == "fixed3":
        fields += b"Content-Length: 3\r\n"
        payload = body
    else:
        assert case in ("chunked3", "chunked4096", "chunks128", "split3")
        fields += b"Transfer-Encoding: chunked\r\n"
        size = 32 if case == "chunks128" else len(body)
        prefix = f"{size:x}\r\n".encode("ascii")
        payload = b"".join(prefix + body[i:i + size] + b"\r\n" for i in range(0, len(body), size))
        payload += b"0\r\n\r\n"
    sends = []
    for close in (b"", b"Connection: close\r\n"):
        head = run.request(b"POST", b"/echo", fields + close)
        # Split after the first payload octet. TCP may still coalesce the writes.
        if case == "split3":
            sends.append((head + payload[:4], payload[4:]))
        else:
            sends.append((head + payload,))
    return body, sends


def drive(case, rounds):
    body, sends = packets(case)
    samples, signatures = [], {}
    for _ in range(rounds):
        start = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", PORT), 6) as peer, peer.makefile("rb") as reader:
            if case == "split3":
                peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for i in range(run.PER_CONNECTION):
                last = i == run.PER_CONNECTION - 1
                before = int(time.time())
                for part in sends[last]:
                    peer.sendall(part)
                line = reader.readline()
                assert line.startswith(b"HTTP/1.1 200 "), line
                headers, _ = run.read_fields(reader)
                assert run.values(headers, b"content-length") == [str(len(body)).encode()]
                assert b"transfer-encoding" not in headers and b"x-observed-note" not in headers
                closes = [v.lower() for v in run.values(headers, b"connection")]
                assert closes == ([b"close"] if last else [])
                assert reader.read(len(body)) == body
                [stamp] = run.values(headers, b"date")
                assert any(stamp == run.date(t) for t in range(before - 1, int(time.time()) + 1))
                del headers[b"date"]
                key = (line, tuple(headers.items()))
                assert signatures.setdefault(last, key) == key
                if last:
                    assert reader.read(1) == b""
                now = time.perf_counter_ns()
                samples.append(now - start)
                start = now
    return samples, hashlib.sha256(repr(signatures).encode()).hexdigest()[:16]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="paired build directory or CSV for --report")
    parser.add_argument("--rounds", type=int, default=32)
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if not __debug__ or args.rounds < 8 or args.rounds % 8:
        parser.error("enable assertions and use a positive multiple of eight connections")

    # Reuse the six permutations, duplicate baseline, two-client mixed driver,
    # fresh server, process CPU clock and memory readings from the lifetime study.
    schedule.CASES["csharp"] = CASES
    if args.report:
        rows = report.read(args.path)
        report.check(rows, "csharp", args.rounds)
        for group in (("fixed3", "chunked3", "split3"), ("chunked4096", "chunks128")):
            assert len({r["signature"] for r in rows if r["case"] in group}) == 1
        return
    schedule.PORT = PORT
    schedule.MIX = MIX
    run.drive = drive
    if args.server_cpu is not None:
        run.server = partial(schedule.pinned, run.server, args.server_cpu)
    schedule.compare(args.path.resolve(), "csharp", args.rounds)


if __name__ == "__main__":
    main()
