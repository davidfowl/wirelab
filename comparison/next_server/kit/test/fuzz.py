"""Damaged and cut requests must never hang, break the reply format or cause an internal error.
python3 test/fuzz.py [seconds] [seed]"""
import random, socket, sys, time
from concurrent.futures import ThreadPoolExecutor
from lib import *
import pressure as pl

P = [b"GET / HTTP/1.1\r\nHost: a\r\n\r\n", b"HEAD / HTTP/1.0\r\n\r\n", b"POST /echo HTTP/1.1\r\nHost: [::1]:8\r\nContent-Length: 5\r\nExpect: 100-continue\r\n\r\nhello",
     b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n3;a=\"b\"\r\nabc\r\n10\r\n0123456789abcdef\r\n0\r\nX-Note: end\r\n\r\n",
     b"GET http://a:80/x?y=%41 HTTP/1.1\r\nHost: b\r\nConnection: x, close\r\nTransfer-Encoding: gzip;q=\"1,\\\"\", chunked\r\n\r\n", b"CONNECT a:1 HTTP/1.1\r\nHost: a\r\n\r\n", b"\r\n"]
BITS = [b"\r\n", b"\r", b"\n", b" ", b"\t", b"\0", b":", b",", b";", b"\"", b"\\", b"%", b"[", b"]", b"0", b"f", b"/", b"\xff", b"chunked", b"Content-Length: 3\r\n", b"Host: a\r\n"]


def one(sv, seed):
    r = random.Random(seed)
    raw = b"".join(r.choice(P) for _ in range(r.randint(1, 5)))
    for _ in range(r.choice((0, 1, 1, 2, 5))):
        i = r.randrange(len(raw) + 1); j = min(len(raw), i + r.choice((0, 0, 1, 2, 20)))
        raw = raw[:i] + r.choice(BITS + [b""]) + raw[j:]
    if r.random() < .2: raw = raw[:r.randrange(len(raw) + 1)]
    out = []
    for cuts in (0, 1, 3):
        at, chunks = 0, sorted(r.randrange(len(raw) + 1) for _ in range(cuts))
        with sv.dial(8) as s:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for c in chunks + [len(raw)]:
                s.sendall(raw[at:c]); at = c
                if cuts: time.sleep(.0003)
            s.shutdown(socket.SHUT_WR)
            out.append(re.sub(rb"Date: [^\r]*", b"Date", read_all(s)))
    assert out[0] == out[1] == out[2], (seed, raw, out)     # the same bytes, the same replies
    assert not out[0] or out[0].startswith(b"HTTP/1.1 "), (seed, raw, out[0])
    return len(raw)


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 20
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else int(time.time()) * 1000
    with Server() as sv:
        end, n = time.time() + secs, 0
        with ThreadPoolExecutor(16) as p:
            while time.time() < end:
                for _ in p.map(lambda k: one(sv, k), range(seed + n, seed + n + 500)): pass
                n += 500
        print("fuzz ok:", n, "inputs from seed", seed)
        # a 1 MiB echo read slowly through a small window
        data = random.Random(seed).randbytes(1 << 20)
        with sv.dial(20, rcvbuf=4096) as s:
            s.sendall(b"POST /echo HTTP/1.1\r\nHost: a\r\nContent-Length: 1048576\r\n\r\n" + data + P[0])
            s.shutdown(socket.SHUT_WR)
            out = b""
            while d := s.recv(3000):
                out += d
                if len(out) % 7 == 0: time.sleep(.002)
        r = parse(out)
        assert [x[0] for x in r] == [200, 200] and r[0][2] == data
        print("slow reader ok")
        # everything at once
        a = pl.flood(sv, 400, pl.HEAD % (pl.MB, b"") + b"x" * (pl.MB - 1))
        b = pl.flood(sv, 3000, b"GET / HTTP/1.1\r\nHost: a\r\nX: " + b"a" * 8000)
        c = pl.flood(sv, 3000, pl.HEAD % (pl.MB, b"") + b"x" * 16384)
        assert pl.state("mixed", sv)


main()
