"""What one connection may say, and what it gets. python3 test/wire.py"""
import random, socket, sys, time
from lib import *

H = "Host: a\r\n"
N = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"                     # shows whether the connection lived on
fails = 0


def check(name, got, want):
    global fails
    if got != want:
        fails += 1
        print("FAIL", name, "got", repr(got)[:300], "want", want)


def req(line="GET / HTTP/1.1", fields=H, body=""):
    return (line + "\r\n" + fields + "\r\n" + body).encode("latin1")


def codes(sv, raw, methods=()):
    return [r[0] for r in ask(sv, raw, methods)]


def post(fields="", body="", line="POST /echo HTTP/1.1"):
    return req(line, H + fields, body)


def chunked(body, extra=""):
    return post("Transfer-Encoding: chunked\r\n" + extra, body)


OK, BAD = [200, 200], [400]
LONG = "a" * (8192 - len("GET / HTTP/1.1") )
TABLE = [
    # targets
    (req("GET /?q=1 HTTP/1.1"), OK), (req("GET /x HTTP/1.1"), [404, 200]), (req("GET //x HTTP/1.1"), [404, 200]),
    (req("GET http://a/ HTTP/1.1"), OK), (req("GET HTTP://b.c:80 HTTP/1.1"), OK), (req("GET http://a?x HTTP/1.1"), OK),
    (req("GET http:///x HTTP/1.1"), BAD), (req("GET http://u@h/ HTTP/1.1"), BAD), (req("GET https://a/ HTTP/1.1"), [421]),
    (req("GET a HTTP/1.1"), BAD), (req("GET * HTTP/1.1"), BAD), (req("OPTIONS * HTTP/1.1"), [404, 200]),
    (req("OPTIONS *a HTTP/1.1"), BAD), (req("GET /%4 HTTP/1.1"), BAD), (req("GET /%41 HTTP/1.1"), [404, 200]),
    (req("GET /%zz HTTP/1.1"), BAD), (req("GET /a#b HTTP/1.1"), BAD), (req("GET /a\"b HTTP/1.1"), BAD),
    (req("GET /\xe9 HTTP/1.1"), BAD), (req("GET /?a/b?c HTTP/1.1"), OK), (req("CONNECT a:80 HTTP/1.1"), [404]),
    (req("CONNECT a HTTP/1.1"), BAD), (req("CONNECT a: HTTP/1.1"), BAD), (req("CONNECT / HTTP/1.1"), BAD),
    (req("GET /echo HTTP/1.1"), [404, 200]), (req("get / HTTP/1.1"), [404, 200]), (req("PUT / HTTP/1.1"), [404, 200]),
    (req("G(T / HTTP/1.1"), BAD), (req("M-S!x / HTTP/1.1"), [404, 200]),
    # lines
    (req("GET  / HTTP/1.1"), BAD), (req("GET / HTTP/1.1 "), BAD), (req(" GET / HTTP/1.1"), BAD), (req("GET /"), BAD),
    (req("GET / HTTP/1.9"), OK), (req("GET / HTTP/2.0"), [505]), (req("GET / HTTP/0.9"), [505]),
    (req("GET / HTTP/1.10"), BAD), (req("GET / http/1.1"), BAD), (req("GET / HTTP/1,1"), BAD),
    (b"\r\n" + N, OK), (b"\r\n\r\n" + N, BAD), (b"\n" + N, BAD), (b"GET / HTTP/1.1\nHost: a\n\n", BAD),
    (b"GET / HTTP/1.1\r\nHost: a\n\r\n", BAD), (b"GET / HTTP/1.1\r\nHost: a\rX: b\r\n\r\n", BAD), (b"\x16\x03\x01\x02", BAD),
    # the byte after a lone CR is swallowed by a careless reader, so what follows must look right without it
    (b"GET / HTTP/1.1\r\nHost: a\rXY: b\r\n\r\n", BAD), (b"GET / HTTP/1.1\rXHost: a\r\n\r\n", BAD),
    (chunked("5\rXhello\r\n0\r\n\r\n"), BAD), (chunked("0\r\nA: b\rXC: d\r\n\r\n"), BAD),
    (req("GET /" + LONG + " HTTP/1.1"), [404, 200]), (req("GET /" + LONG + "a HTTP/1.1"), [414]),
    # fields
    (req(fields=""), BAD), (req(fields=H + H), BAD), (req(fields="Host:\r\n"), BAD), (req(fields="hOsT:\ta:1 \t\r\n"), OK),
    (req(fields="Host: a b\r\n"), BAD), (req(fields="Host: a:99999\r\n"), BAD), (req(fields="Host: a:x\r\n"), BAD),
    (req(fields="Host: a/b\r\n"), BAD), (req(fields="Host: u@a\r\n"), BAD), (req(fields="Host: [::1]:80\r\n"), OK),
    (req(fields="Host: [1:2:3:4:5:6:7:8]\r\n"), OK), (req(fields="Host: [1:2:3:4:5:6:1.2.3.4]\r\n"), OK),
    (req(fields="Host: [::ffff:1.2.3.4]\r\n"), OK), (req(fields="Host: [1::]\r\n"), OK), (req(fields="Host: [v1.a:b]\r\n"), OK),
    (req(fields="Host: [::1::]\r\n"), BAD), (req(fields="Host: [1:2]\r\n"), BAD), (req(fields="Host: [1:2:3:4:5:6:7:8:9]\r\n"), BAD),
    (req(fields="Host: [:1::]\r\n"), BAD), (req(fields="Host: [::1.2.3]\r\n"), BAD), (req(fields="Host: [::1\r\n"), BAD),
    (req(fields="Host: [::1]x\r\n"), BAD), (req(fields="Host: [::12345]\r\n"), BAD), (req(fields="Host: [1:]\r\n"), BAD),
    (req(fields="Host : a\r\n"), BAD), (req(fields=" Host: a\r\n"), BAD), (req(fields=H + " folded\r\n"), BAD),
    (req(fields=H + "novalue\r\n"), BAD), (req(fields=H + ": x\r\n"), BAD), (req(fields=H + "a b: x\r\n"), BAD),
    (req(fields=H + "X: a\0b\r\n"), BAD), (req(fields=H + "X: a\x7fb\r\n"), BAD), (req(fields=H + "X:\r\n"), OK),
    (req(fields=H + "X: \xe9\t\"\r\n"), OK), (req(fields=H + "X: 1\r\n" * 99), OK), (req(fields=H + "X: 1\r\n" * 100), [431]),
    (req(fields=H + "X: " + "a" * 8189 + "\r\n"), OK), (req(fields=H + "X: " + "a" * 8190 + "\r\n"), [431]),
    (req(fields=H + ("X: " + "a" * 7000 + "\r\n") * 10), [431]),
    # connection and version
    (req(fields=H + "Connection: Close\r\n"), [200]), (req(fields=H + "Connection: x , CLOSE\r\n"), [200]),
    (req(fields=H + "Connection: x\r\nConnection: close\r\n"), [200]), (req(fields=H + "Connection: closed\r\n"), OK),
    (req("GET / HTTP/1.0", ""), [200]), (req("GET / HTTP/1.0", "Connection: keep-alive\r\n"), [200]), (req("GET / HTTP/1.0", H + H), BAD),
    (req("POST /echo HTTP/1.0", "Expect: 100-continue\r\nContent-Length: 1\r\n", "a"), [200]),
    (req("POST /echo HTTP/1.0", "Transfer-Encoding: chunked\r\n", "0\r\n\r\n"), BAD),
    (post("Expect: 100-Continue\r\nContent-Length: 1\r\n", "a"), [100, 200, 200]), (post("Expect: 100-continue\r\n"), OK),
    (post("Expect: 100-continue\r\nContent-Length: 1048577\r\n"), [413]), (post("Expect: x\r\n"), [417]),
    # lengths
    (post("Content-Length: 05\r\n", "hello"), OK), (post("Content-Length: 0\r\n"), OK), (post(), OK),
    *[(post(f"Content-Length: {v}\r\n", "hello"), BAD) for v in ("+5", "-5", "5,5", "5, 6", "0x5", "5 5", "", "5.0", "\x0b5", "\xb2")],
    (post("Content-Length: 5\r\nContent-Length: 5\r\n", "hello"), BAD), (post("Content-Length: 99999999999999999999999\r\n"), [413]),
    (post("Content-Length: 18446744073709551621\r\n", "hello"), [413]),
    (req(fields=H + "Content-Length: 3\r\n", body="abc"), OK), (req(fields=H + "Content-Length: 3\r\n", body="ab"), BAD),
    # codings
    (post("Transfer-Encoding: chunked\r\nContent-Length: 5\r\n", "0\r\n\r\n"), BAD),
    (post("Content-Length: 5\r\nTransfer-Encoding: chunked\r\n", "0\r\n\r\n"), BAD),
    (post("Transfer-Encoding:\tCHUNKED \r\n", "0\r\n\r\n"), OK),
    *[(post(f"Transfer-Encoding: {v}\r\n", "0\r\n\r\n"), [501]) for v in ("gzip, chunked", "gzip;a=\"b,c\", chunked", "a;b=c ,\tchunked")],
    *[(post(f"Transfer-Encoding: {v}\r\n", "0\r\n\r\n"), BAD) for v in
      ("chunked, gzip", "gzip", "identity", "chunked, chunked", "chunked,", ",chunked", "", "chunked;a=b", "xchunked", "\x0bchunked", "chunked x", "\"chunked\"")],
    (post("Transfer-Encoding: chunked\r\nTransfer-Encoding: chunked\r\n", "0\r\n\r\n"), BAD),
    # chunks
    *[(chunked(b), OK) for b in ("5\r\nhello\r\n0\r\n\r\n", "0005\r\nhello\r\n000\r\n\r\n", "A\r\n0123456789\r\n0\r\n\r\n",
      "5;a\r\nhello\r\n0;b=c\r\n\r\n", "5;a=\"x;\\\"y\"\r\nhello\r\n0\r\n\r\n", "5 ; a = b;c\r\nhello\r\n0\r\n\r\n", "0" * 40 + "5\r\nhello\r\n0\r\n\r\n",
      "0\r\nX: y\r\nContent-Length: 9\r\n\r\n", "0\r\n" + "X: y\r\n" * 100 + "\r\n")],
    *[(chunked(b), BAD) for b in ("5\r\nhelloX\r\n0\r\n\r\n", "5\r\nhello\n0\r\n\r\n", "5\nhello\r\n0\r\n\r\n", "5 \r\nhello\r\n0\r\n\r\n", " 5\r\nhello\r\n0\r\n\r\n",
      "+5\r\nhello\r\n0\r\n\r\n", "0x5\r\nhello\r\n0\r\n\r\n", "-1\r\n", "\r\n", "g\r\n", "5;\r\nhello\r\n0\r\n\r\n", "5;a=\r\nhello\r\n0\r\n\r\n",
      "5;a=\"b\r\nhello\r\n0\r\n\r\n", "5;a\n\r\nhello", "0\r\nbad\r\n\r\n", "0\r\n X: y\r\n\r\n", "0\r\nX : y\r\n\r\n", "5\r\nhello\r\n", "5\r\nhello\r\n0\r\n",
      "5;" + "a" * 8191 + "\r\n")],
    (chunked("5;" + "a" * 8000 + "\r\nhello\r\n5;" + "a" * 8000 + "\r\nhello\r\n5;" + "a" * 8000 + "\r\nhello\r\n0\r\n\r\n"), BAD),
    *[(chunked(b), [413]) for b in ("100001\r\n", "100000000\r\n", "10000000000000005\r\nhello", "ffffffffffffffff\r\n", "5\r\nhello\r\n100000\r\n")],
    (chunked("0\r\n" + "X: y\r\n" * 101 + "\r\n"), [431]), (chunked("0\r\n" + ("X: " + "a" * 8000 + "\r\n") * 9 + "\r\n"), [431]),
]


def main():
    with Server() as sv:
        for raw, want in TABLE:
            tail = b"" if want == BAD and raw.endswith((b"ab", b"hello\r\n", b"0\r\n")) else N
            got = ask(sv, raw + tail, () if not raw.startswith(b"HEAD") else ("HEAD",))
            check(raw[:90], [r[0] for r in got], want)
            for i, r in enumerate(got):
                last = i == len(got) - 1
                if r[0] >= 400 and r[0] != 404:
                    check(("refusal", raw[:60]), (r[2], r[1].get("connection"), last), (b"", "close", True))
                if r[0] == 200 and want in ([200], [100, 200]):
                    check(("close", raw[:60]), r[1].get("connection"), "close")
        # refusals come at the bad line, without the rest of the request and without a FIN
        for raw in (b"GET  / HTTP/1.1\r\n", b"GET / HTTP/1.1\r\nHost : a\r\n", b"\x16\x03", N[:-2] + b"X\n", post("Content-Length: 1048577\r\n")):
            check(("early", raw), ask(sv, raw, fin=False)[0][0] in (400, 413), True)
        # content
        r = ask(sv, req("HEAD / HTTP/1.1") + req("HEAD /x HTTP/1.1") + N, ("HEAD", "HEAD"))
        check("head", [(x[0], x[1]["content-length"], x[2]) for x in r], [(200, "12", b""), (404, "9", b""), (200, "12", b"Hello World!")])
        check("fields", {k: v for k, v in r[0][1].items() if k != "date"}, {k: v for k, v in r[2][1].items() if k != "date"})
        for t, want in (("X-Note: end", "yes"), ("x-nOTE:end\t", "yes"), ("X-Note: End", None), ("X-Note: ends", None), ("X-Not: end", None)):
            r = ask(sv, chunked("1\r\na\r\n0\r\n" + t + "\r\n\r\n") + N)
            check(t, (r[0][1].get("x-observed-note"), r[0][2], r[1][0]), (want, b"a", 200))
        check("note in head", ask(sv, chunked("0\r\n\r\n", "X-Note: end\r\n"))[0][1].get("x-observed-note"), None)
        r = ask(sv, chunked("0\r\nX-Note: end\r\n\r\n") + chunked("0\r\n\r\n"))
        check("note forgotten", [x[1].get("x-observed-note") for x in r], ["yes", None])

        # any cut, and an end at any byte
        whole = (b"\r\n" + chunked("3;x=\"y\"\r\na\r\n\r\n0B\r\n0123456789\n\r\n0\r\nX-Note:end\r\n\r\n") + post("Content-Length: 4\r\n", "\0\xff\r\n") +
                 req("GET /none HTTP/1.1") + req("HEAD / HTTP/1.1", H + "Connection: close\r\n"))
        def shape(raw, cuts):
            with sv.dial() as s:
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                at = 0
                for c in cuts + [len(raw)]:
                    s.sendall(raw[at:c]); at = c
                    if c < len(raw): time.sleep(.0005)
                return [(x[0], x[2]) for x in parse(read_all(s), ("", "", "", "HEAD"))]
        want = [(200, b"a\r\n0123456789\n"), (200, b"\0\xff\r\n"), (404, b"Not found"), (200, b"")]
        for c in range(1, len(whole)):
            check(("cut", c), shape(whole, [c]), want)
        check("byte by byte", shape(whole, list(range(1, len(whole)))), want)
        one = chunked("3\r\nabc\r\n0\r\nX: y\r\n\r\n")
        for c in range(1, len(one)):
            check(("eof", c), codes(sv, one[:c]), [400])
            check(("eof after one", c), codes(sv, N + one[:c]), [200, 400])
        check("only CRLF", codes(sv, b"\r\n"), [])
        check("nothing", codes(sv, b""), [])
        # 100-continue is sent before the body
        with sv.dial() as s:
            s.sendall(post("Expect: 100-continue\r\nContent-Length: 2\r\n"))
            check("100", s.recv(100), b"HTTP/1.1 100 Continue\r\n\r\n")
            s.sendall(b"ab"); check("then 200", parse(s.recv(1000))[0][2], b"ab")

        # sizes around every boundary, fixed and chunked, several on one connection
        rnd = random.Random(1)
        for size in (1, 511, 512, 513, 16383, 16384, 16385, 32768, 32769, 524307, (1 << 20) - 1, 1 << 20):
            data = rnd.randbytes(size)
            c, at = b"", 0
            while at < size:
                k = rnd.choice((1, 7, 1000, 16384, 70000)); c += b"%x\r\n" % len(data[at:at+k]) + data[at:at+k] + b"\r\n"; at += k
            for raw in (post(f"Content-Length: {size}\r\n") + data, chunked("") + c + b"0\r\n\r\n"):
                r = ask(sv, raw + raw + N)
                check(("size", size), [x[0] for x in r] + [x[2] == data for x in r[:2]], [200, 200, 200, True, True])
        tiny = chunked("1\r\nz\r\n" * (1 << 20) + "0\r\n\r\n")
        check("one-byte chunks", ask(sv, tiny)[0][2] == b"z" * (1 << 20), True)
        check("one-byte chunks over", codes(sv, chunked("1\r\nz\r\n" * ((1 << 20) + 1) + "0\r\n\r\n")), [413])
        # many pipelined requests whose replies are read late
        with sv.dial(20) as s:
            import threading
            n = 100000
            t = threading.Thread(target=lambda: s.sendall(N * n)); t.start()
            time.sleep(1)
            seen, last = 0, b""
            while seen < n:
                d = s.recv(1 << 20); assert d
                seen += (last + d).count(b"Hello World!"); last = d[-11:]
            t.join(); check("pipeline", seen, n)
        # a refused upload that keeps coming still gets its reply
        with sv.dial() as s:
            s.sendall(post("Content-Length: 9999999\r\n")); time.sleep(.05)
            s.sendall(b"x" * 9999999)
            check("late upload", [x[0] for x in parse(read_all(s))], [413])
        check("alive", get(sv) < 1, True)
    print("wire:", "FAILED %d" % fails if fails else "ok")
    sys.exit(fails > 0)


main()
