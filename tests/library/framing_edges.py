"""Malformed lengths, chunk sizes and leading empty lines on the public servers.

Each case came from a published CVE in another server. All three servers must
give the same answer, send one reply and never repeat request bytes in an
error. See evidence/cves and spec/FRAMING.md."""
import re
import socket
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES

MARK = b"MARK-7f3a"
GET = b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
BODY = b"01234"


def post(fields, body=b""):
    return b"POST /echo HTTP/1.1\r\nHost: x\r\nConnection: close\r\n" + fields + b"\r\n" + body


def chunked(size_line, rest=b"01234\r\n0\r\n\r\n"):
    return post(b"Transfer-Encoding: chunked\r\n", size_line + b"\r\n" + rest)


def head(lines=0, size=0):
    """A GET whose head has this many field lines, or this many bytes in all."""
    start = b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
    if lines:
        return start + b"X:\r\n" * (lines - 2) + b"\r\n"
    rest = size - len(start) - 2 - 8 * 8000
    return start + (b"X:" + b"a" * 7996 + b"\r\n") * 8 + b"X:" + b"a" * (rest - 4) + b"\r\n\r\n"


def request_line(start, size):
    """A request line of this many bytes, padded with `a` after its start."""
    end = b" HTTP/1.1"
    return (start + b"a" * (size - len(start) - len(end)) + end + b"\r\nHost: x\r\nConnection: close\r\n\r\n")


def credentials(field, value):
    return b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n" + field + b": " + value + b"\r\n\r\n"


# (what, CVE that prompted it, request bytes, status, echoed body or None)
CASES = [
    # A space inside the number once made "1 0" count as 10 (CVE-2018-7159).
    ("space inside Content-Length", "CVE-2018-7159", post(b"Content-Length: 1 0\r\n", b"0123456789"), 400, None),
    ("tab inside Content-Length", "CVE-2018-7159", post(b"Content-Length: 1\t0\r\n", b"0123456789"), 400, None),
    ("signed Content-Length", "CVE-2018-7159", post(b"Content-Length: +5\r\n", BODY), 400, None),
    ("hexadecimal Content-Length", "CVE-2018-7159", post(b"Content-Length: 0x5\r\n", BODY), 400, None),
    ("two different lengths in one field", "CVE-2018-7159", post(b"Content-Length: 5, 6\r\n", BODY), 400, None),
    # RFC 9110 §8.6 lets a recipient accept identical lengths. nginx and Go
    # refuse any repeat, and so do we (#104).
    ("the same length twice in one field", "RFC 9110 §8.6", post(b"Content-Length: 5,5\r\n", BODY), 400, None),
    ("the same length on two lines", "RFC 9110 §8.6", post(b"Content-Length: 5\r\nContent-Length: 5\r\n", BODY), 400, None),
    ("a length of zero, then another length", "RFC 9110 §8.6", post(b"Content-Length: 0\r\nContent-Length: 5\r\n", BODY), 400, None),
    ("the same length spelled 5 and 05", "RFC 9110 §8.6", post(b"Content-Length: 5\r\ncontent-length: 05\r\n", BODY), 400, None),
    ("a leading zero in one length", "RFC 9110 §8.6", post(b"Content-Length: 05\r\n", BODY), 200, BODY),
    ("two Authorization fields", "nginx http_headers_multi.t", b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nAuthorization: a " + MARK + b"\r\nAuthorization: b\r\n\r\n", 400, None),
    ("two Proxy-Authorization fields", "nginx http_headers_multi.t", b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nProxy-Authorization: a\r\nproxy-authorization: a\r\n\r\n", 400, None),
    ("one Authorization field", "nginx http_headers_multi.t", b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nAuthorization: a\r\n\r\n", 200, b"Hello World!"),
    ("one Proxy-Authorization field", "evidence/MUTATION.md", b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nProxy-Authorization: a\r\n\r\n", 200, b"Hello World!"),
    # Above the body limit of 16 MiB. The last one is the limit with one more
    # digit. A parser that stops counting at the limit reads it as the limit (#89).
    ("a length one above the body limit", "RFC 9110 §8.6", post(b"Content-Length: 16777217\r\n", BODY), 413, None),
    ("the body limit with a zero added", "RFC 9110 §8.6", post(b"Content-Length: 167772160\r\n", BODY), 413, None),
    # Optional white space around a value is not part of it (CVE-2019-15606).
    ("space after Content-Length", "CVE-2019-15606", post(b"Content-Length: 5 \r\n", BODY), 200, BODY),
    ("tab after Content-Length", "CVE-2019-15606", post(b"Content-Length: 5\t\r\n", BODY), 200, BODY),
    ("space after chunked", "CVE-2019-15606", post(b"Transfer-Encoding: chunked \r\n", b"5\r\n01234\r\n0\r\n\r\n"), 200, BODY),
    # An empty list element in Transfer-Encoding. The differential fuzzer found
    # all three servers accepting these (#88). Go, nginx and h11 refuse them.
    ("a comma after chunked", "RFC 9112 §6.1", post(b"Transfer-Encoding: chunked,\r\n", b"5\r\n01234\r\n0\r\n\r\n"), 400, None),
    ("a comma before chunked", "RFC 9112 §6.1", post(b"Transfer-Encoding: ,chunked\r\n", b"5\r\n01234\r\n0\r\n\r\n"), 400, None),
    ("an empty Transfer-Encoding line before chunked", "RFC 9112 §6.1",
     post(b"Transfer-Encoding:\r\nTransfer-Encoding: chunked\r\n", b"5\r\n01234\r\n0\r\n\r\n"), 400, None),
    ("an empty Transfer-Encoding line after chunked", "RFC 9112 §6.1",
     post(b"Transfer-Encoding: chunked\r\nTransfer-Encoding: \r\n", b"5\r\n01234\r\n0\r\n\r\n"), 400, None),
    ("CHUNKED in capitals", "RFC 9112 §7", post(b"Transfer-Encoding: CHUNKED\r\n", b"5\r\n01234\r\n0\r\n\r\n"), 200, BODY),
    ("vertical tab after chunked", "CVE-2019-15606", post(b"Transfer-Encoding: chunked\x0b\r\n", b"5\r\n01234\r\n0\r\n\r\n"), 400, None),
    ("space before the colon", "CVE-2019-15606", post(b"Content-Length : 5\r\n", BODY), 400, None),
    ("chunked with a length", "CVE-2019-15606", post(b"Transfer-Encoding: chunked\r\nContent-Length: 5\r\n", b"5\r\n01234\r\n0\r\n\r\n"), 400, None),
    # A chunk size too large to count must not wrap to a small one
    # (CVE-2013-2028, CVE-2015-3183, CVE-2002-0392).
    ("chunk size of 17 hex digits", "CVE-2013-2028", chunked(b"F" * 17, b"abc"), 413, None),
    ("chunk size of 2^63 - 1", "CVE-2013-2028", chunked(b"7FFFFFFFFFFFFFFF", b"abc"), 413, None),
    ("chunk size that is 5 modulo 2^32", "CVE-2015-3183", chunked(b"100000005"), 413, None),
    ("chunk size with 40 leading zeros", "CVE-2015-3183", chunked(b"0" * 40 + b"5"), 200, BODY),
    ("space after the chunk size", "CVE-2015-3183", chunked(b"5 "), 400, None),
    ("negative chunk size", "CVE-2002-0392", chunked(b"-5"), 400, None),
    # RFC 9112 §2.2 says a server SHOULD ignore at least one empty line before
    # a request line. Go's test client sends a CRLF after a body. We skip
    # exactly one CRLF. Skipping without a bound was CVE-2003-0132.
    ("one empty line before the request", "CVE-2003-0132", b"\r\n" + GET, 200, b"Hello World!"),
    ("a CRLF after a body, then a request", "Go TestServerConnectionReuse",
     b"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\n" + BODY + b"\r\n" + GET, 200, BODY, 2),
    ("a CRLF after a body, then nothing", "Go TestServerConnectionReuse", post(b"Content-Length: 5\r\n", BODY + b"\r\n"), 200, BODY),
    ("two empty lines before the request", "CVE-2003-0132", b"\r\n\r\n" + GET, 400, None),
    ("100,000 empty lines before the request", "CVE-2003-0132", b"\r\n" * 100000 + GET, 400, None),
    ("a bare LF before the request", "CVE-2003-0132", b"\n" + GET, 400, None),
    ("an empty line, then a bare LF", "CVE-2003-0132", b"\r\n\n" + GET, 400, None),
    # RFC 9112 Appendix C. An HTTP/1.0 client gets one reply and a close, no
    # interim reply, and may omit Host. Go, nginx and Kestrel serve them (#106).
    ("HTTP/1.0 without Host", "nginx-tests helpers", b"GET / HTTP/1.0\r\n\r\n", 200, b"Hello World!"),
    ("HTTP/1.0 asking for keep-alive", "Go TestHTTP10ConnectionHeader",
     b"GET / HTTP/1.0\r\nHost: x\r\nConnection: keep-alive\r\n\r\n", 200, b"Hello World!"),
    ("two HTTP/1.0 requests in one write", "RFC 9112 Appendix C", b"GET / HTTP/1.0\r\n\r\n" * 2, 200, b"Hello World!"),
    ("HTTP/1.0 POST with a length", "RFC 9112 Appendix C", b"POST /echo HTTP/1.0\r\nContent-Length: 5\r\n\r\n" + BODY, 200, BODY),
    ("HTTP/1.0 with Expect: 100-continue", "RFC 9110 §10.1.1",
     b"POST /echo HTTP/1.0\r\nExpect: 100-continue\r\nContent-Length: 5\r\n\r\n" + BODY, 200, BODY),
    ("HTTP/1.0 with Transfer-Encoding", "RFC 9112 §6.1",
     b"POST /echo HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n5\r\n01234\r\n0\r\n\r\n", 400, None),
    ("HTTP/1.0 CONNECT", "RFC 9112 Appendix C", b"CONNECT x:443 HTTP/1.0\r\n\r\n", 400, None),
    ("HTTP/1.1 without Host", "RFC 9112 §3.2", b"GET / HTTP/1.1\r\n\r\n", 400, None),
    # Found by fault injection: nothing noticed a server that refused a
    # field name of one letter.
    ("a field name of one letter", "evidence/MUTATION.md", b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nX: 1\r\n\r\n", 200, b"Hello World!"),
    ("a field with no name", "evidence/MUTATION.md", b"GET / HTTP/1.1\r\nHost: x\r\n: 1\r\n\r\n", 400, None),
    ("HTTP/1.0 spelled in lower case", "RFC 9112 §2.3", b"GET / http/1.0\r\n\r\n", 400, None),
    # A major version we do not speak gets 505 and a short text that says why, the same
    # from all three servers. No test of the public servers compared it before (#88, #124).
    ("HTTP/2.0 gets a short text", "RFC 9110 §15.6.6", b"GET / HTTP/2.0\r\nHost: x\r\n\r\n", 505, b"HTTP/1.1 required\n"),
    ("HEAD with HTTP/2.0", "RFC 9110 §15.6.6", b"HEAD / HTTP/2.0\r\nHost: x\r\n\r\n", 505, None),
    # A head past 100 field lines or 64 KiB gets 431 from all three servers.
    # One line past 8 KiB is a 400. Found by the public CVE test (#109).
    ("100 field lines", "RFC 6585 §5", head(lines=100), 200, b"Hello World!"),
    ("101 field lines", "RFC 6585 §5", head(lines=101), 431, None),
    ("a head of 65536 bytes", "RFC 6585 §5", head(size=65536), 200, b"Hello World!"),
    ("a head of 65537 bytes", "RFC 6585 §5", head(size=65537), 431, None),
    ("one field line of 8193 bytes", "RFC 6585 §5", b"GET / HTTP/1.1\r\nHost: x\r\nX:" + b"a" * 8191 + b"\r\n\r\n", 400, None),
    # A request line past 8,192 bytes. 414 when the target is too long, 501
    # when the method never ends, 400 when it was malformed already (#133).
    ("a request line of 8192 bytes", "RFC 9112 §3", request_line(b"GET /?", 8192), 200, b"Hello World!"),
    ("a request line of 8193 bytes", "RFC 9112 §3", request_line(b"GET /?", 8193), 414, None),
    *[(f"a request line of {size} bytes", "RFC 9112 §3", request_line(b"GET /?", size), 414, None) for size in range(8194, 8203)],
    ("a long line with two spaces before the version", "RFC 9112 §3", request_line(b"GET /", 8190).replace(b" HTTP", b"  HTTP", 1).replace(b"/1.1", b"/1.1aaa", 1), 400, None),
    ("a long line with no target", "RFC 9112 §3", b"GET  " + b"a" * 9000 + b" HTTP/1.1\r\nHost: x\r\n\r\n", 400, None),
    ("a target of 20000 bytes", "RFC 9112 §3", request_line(b"GET /?", 20000), 414, None),
    ("a long target after an empty line", "RFC 9112 §3", b"\r\n" + request_line(b"GET /?", 9000), 414, None),
    ("a method of 9000 bytes", "RFC 9112 §3", request_line(b"M", 9000), 501, None),
    ("a long line that starts with a space", "RFC 9112 §3", request_line(b" /", 9000), 400, None),
    ("a long line with a control byte in the target", "RFC 9112 §3", request_line(b"GET /\x01", 9000), 400, None),
    ("a long line with a fragment", "RFC 9112 §3", request_line(b"GET /#", 9000), 400, None),
    ("a long version", "RFC 9112 §3", request_line(b"GET / HTTP/1.1", 9000), 400, None),
    # Fault injection showed these untested on an over-long line (#89).
    ("a long line with a bad first byte", "RFC 9112 §3", request_line(b"@ET /?", 9000), 400, None),
    ("a long line with a tab in the target", "RFC 9112 §3", request_line(b"GET /\t", 9000), 400, None),
    ("a long line with a byte above ASCII in the target", "RFC 9112 §3", request_line(b"GET /\x80", 9000), 400, None),
    ("a long target with the first and last visible bytes", "RFC 9112 §3", request_line(b"GET /?!~", 9000), 414, None),
    ("a method that ends at the limit", "RFC 9112 §3", request_line(b"M" * 8191 + b" /", 9000), 400, None),
    # Two spaces in a row are malformed before the version is looked at.
    ("no target, and a version we do not serve", "RFC 9112 §3", b"GET  HTTP/2.0\r\nHost: x\r\n\r\n", 400, None),
    # Repeated lines may arrive joined with a comma (RFC 9110 §5.3, #130).
    *[(f"{field.decode()}: {value.decode()}", "RFC 9110 §11.4", credentials(field, value), 400, None)
      for field in (b"Authorization", b"Proxy-Authorization")
      for value in (b"Basic YTpi, Basic YTpj", b"Basic YTpi,Basic YTpj", b"abc, def", b"Basic YTpi,", b"Negotiate YQ==, YTpj==",
                    b'Digest a="b, Basic YTpj', b'Digest a="b", Basic YTpj', b"Basic YTpi, , a=b")],
    *[(f"Authorization: {value.decode()}", "RFC 9110 §11.4", credentials(b"Authorization", value), 200, b"Hello World!")
      for value in (b"Basic YTpi", b"Bearer a.b-c_d~e+f/g==", b"abc", b'Digest username="a, Basic b", realm="x\\", y", nc=1 , qop = auth',
                    b'Digest a=b,  nc  =  1',
                    b"AWS4-HMAC-SHA256 Credential=AK/20130524/us-east-1/s3/aws4_request, SignedHeaders=host;range, Signature=fe5f80")],
    # No label of a host name may be empty. nginx refuses two dots in a row
    # (http_host.t). We refuse a leading dot too, and keep one trailing dot (#107).
    *[(f"Host: {host.decode()}", "nginx http_host.t", b"GET / HTTP/1.1\r\nHost: " + host + b"\r\nConnection: close\r\n\r\n", 400, None)
      for host in (b".", b"..examp-LE.com", b"a..b", b".example.com", b"example.com..", b"a..b:80")],
    *[(f"target {target.decode()}", "nginx http_host.t", b"GET " + target + b" HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n", 400, None)
      for target in (b"http://./", b"http://com.exa-m.45..:/", b"http://.x/")],
    *[(f"Host: {host.decode()}", "RFC 3986 §3.2.2", b"GET / HTTP/1.1\r\nHost: " + host + b"\r\nConnection: close\r\n\r\n", 200, b"Hello World!")
      for host in (b"example.com.", b"a.b.c:8080", b"x.", b"1.2.3.4")],
    # An error reply must not repeat what the client sent
    # (CVE-2012-0053, CVE-2007-6203, CVE-2006-3918).
    ("control byte in the target", "CVE-2007-6203", b"GET /<" + MARK + b">\x01 HTTP/1.1\r\nHost: x\r\n\r\n", 400, None),
    ("space in a field name", "CVE-2012-0053", b"GET / HTTP/1.1\r\nHost: x\r\nBad " + MARK + b": 1\r\n\r\n", 400, None),
    ("target longer than a line", "CVE-2012-0053", b"GET /" + MARK + b"a" * 9000 + b" HTTP/1.1\r\nHost: x\r\n\r\n", 414, None),
    ("field longer than a line", "CVE-2012-0053", b"GET / HTTP/1.1\r\nHost: x\r\nCookie: " + MARK + b"a" * 9000 + b"\r\n\r\n", 400, None),
    ("Expect value that is not a token", "CVE-2006-3918", b"GET / HTTP/1.1\r\nHost: x\r\nExpect: <" + MARK + b">\r\n\r\n", 400, None),
    ("Expect value we do not support", "CVE-2006-3918", b"GET / HTTP/1.1\r\nHost: x\r\nExpect: " + MARK + b"\r\n\r\n", 417, None),
    ("bad version", "CVE-2007-6203", b"GET / HTTP/9.9" + MARK + b"\r\nHost: x\r\n\r\n", 400, None),
]


def exchange(port, data):
    """Everything the server sends until it closes."""
    with socket.create_connection(("127.0.0.1", port), 5) as peer:
        peer.settimeout(5)
        try:
            peer.sendall(data)
        except OSError:
            pass  # The server may refuse and close before a long request is sent.
        received = b""
        try:
            while chunk := peer.recv(65536):
                received += chunk
        except ConnectionResetError:
            pass
        return received


def check_case(name, port, what, data, status, body, replies=1):
    start = time.monotonic()
    where = f"{name}, {what}"
    try:
        reply = exchange(port, data)
    except socket.timeout:
        raise AssertionError(f"{where}: no reply and no close in 5 s") from None
    took = time.monotonic() - start
    assert took < 3, f"{where}: took {took:.1f} s"
    # Count status lines. The text of a 505 also holds "HTTP/1.1 ".
    count = len(re.findall(rb"HTTP/1\.1 \d{3} ", reply))
    assert count == replies, f"{where}: {count} replies"
    head, _, content = reply.partition(b"\r\n\r\n")
    got = int(head.split(b" ", 2)[1])
    assert got == status, f"{where}: status {got}, expected {status}"
    if body is None:
        assert content == b"", f"{where}: the error reply has a body of {len(content)} bytes"
        assert MARK not in reply, f"{where}: the error reply repeats request bytes"
        assert b"connection: close" in head.lower(), f"{where}: the error reply does not announce the close"
    else:
        if b" HTTP/1.0\r\n" in data:
            assert b"connection: close" in head.lower(), f"{where}: the reply to HTTP/1.0 does not announce the close"
        if replies > 1:
            # Each further reply must be the GET's own 200, not a reply to the stray line.
            rest = content[len(body):]
            content = content[:len(body)]
            assert rest.count(b"HTTP/1.1 200") == replies - 1, f"{where}: later replies {rest[:40]!r}"
        assert content == body, f"{where}: body {content!r}"


def check(name):
    command, port = EXAMPLES[name]
    with server(command + [str(port)], port):
        for what, _, data, status, body, *more in CASES:
            check_case(name, port, what, data, status, body, *more)
        reply = exchange(port, GET)
        assert reply.startswith(b"HTTP/1.1 200"), f"{name}: no reply after the malformed requests"
    refused = sum(case[4] is None for case in CASES)
    print(name, f"{refused} malformed requests refused with an empty reply, {len(CASES) - refused} accepted, then served a GET", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in sys.argv[1:] or EXAMPLES:
        check(name)
