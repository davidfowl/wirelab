"""Requirements of RFC 9112 and RFC 9110 that no other public test held.

evidence/RFC9112.md lists every requirement of the two RFCs that binds a
server, one sentence a row, with the test that holds it. The rows that had no
test on the public servers got a case here. Each case names its section, the
request and every reply we expect. All three servers must give the same
answer. RULES are checks made on every reply of every case. SWITCHES go to the
handler test applications, which accept one Upgrade protocol and one CONNECT
destination. HANDLER_CASES go to them too, for replies only a handler can
start. GAPS records requirements the servers do not meet yet, each with its
issue.

Run `python -m tests.library.rfc9112 [csharp|blood|rattle]`. Add `--record` to
print each server's answers without judging them, and `--self-test` to check
that each rule refuses a reply that breaks it (no server needed)."""
from email.utils import formatdate, parsedate_to_datetime
import re
import socket
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES
from tests.library.handlers import APPS

HELLO = b"Hello World!"
MISSING = b"Not found"
BODY = b"01234"
MARK = b"MARK-7f3a"
# The successor. If a request leaves the connection open, this gets its own reply.
NEXT = b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
CHUNKS = b"5\r\n01234\r\n0\r\n\r\n"
QUIET = "quiet"        # The server must send nothing yet.
EOF = "eof"            # The client stops sending.
CONTINUE = "continue"  # The server must send 100 Continue, and nothing else, now.
QUIET_SECONDS = 0.15


class Head:
    """The reply to a HEAD: the fields of the GET and no content."""
    def __init__(self, length):
        self.length = length


class Text:
    """A reply that must carry some content. We do not pin the words."""


SERVED = [(200, HELLO), (200, HELLO)]
ECHO = [(200, BODY), (200, HELLO)]
ALONE = [(200, HELLO)]  # Served, and the successor in the same write is not.
BAD = [(400, None)]


def get(fields=b"", target=b"/", version=b"HTTP/1.1", method=b"GET", host=b"Host: x\r\n"):
    return method + b" " + target + b" " + version + b"\r\n" + host + fields + b"\r\n"


def post(fields, body=b"", target=b"/echo"):
    return b"POST " + target + b" HTTP/1.1\r\nHost: x\r\n" + fields + b"\r\n" + body


def line(size):
    """A GET whose request line has this many bytes, CRLF not counted."""
    return b"GET /?" + b"a" * (size - len(b"GET /? HTTP/1.1")) + b" HTTP/1.1\r\nHost: x\r\n\r\n"


# (section, what, request, replies). The request is bytes, or a list of bytes, QUIET, EOF and
# CONTINUE. Bytes get NEXT appended. A reply is (status, body). A body of None is a refusal:
# no content, a close, and nothing after it is served.
CASES = [
    # RFC 9112 §2.2 and RFC 9110 §5.5. A message is octets. Bytes above 127 in a field value
    # are opaque data, not an error.
    ("9110 §5.5", "bytes above 127 in a field value", get(b"X-A: caf\xe9 \x80\xff\r\n"), SERVED),
    ("9110 §5.5", "a tab inside a field value", get(b"X-A: a\tb\r\n"), SERVED),
    ("9110 §5.5", "NUL inside a field value", get(b"X-A: a\0" + MARK + b"\r\n"), BAD),
    ("9110 §5.5", "a control byte inside a field value", get(b"X-A: a\x01b\r\n"), BAD),
    ("9110 §5.5", "DEL inside a field value", get(b"X-A: a\x7fb\r\n"), BAD),
    ("9110 §5.5", "an empty field value", get(b"X-A:\r\n"), SERVED),
    # RFC 9110 §5.1. Field names are case-insensitive, also the two that frame a body.
    ("9110 §5.1", "Content-Length spelled in capitals", post(b"CONTENT-LENGTH: 5\r\n", BODY), ECHO),
    ("9110 §5.1", "Transfer-Encoding spelled in capitals", post(b"TRANSFER-ENCODING: chunked\r\n", CHUNKS), ECHO),
    # RFC 9112 §2.2. Bytes that are not a request get a 400 and a close.
    ("9112 §2.2", "bytes that are not a request", b"\x16\x03\x01\x02\x00\x01\x00\x01\xfc\x03\x03" + MARK + b"\r\n\r\n", BAD),
    ("9112 §2.2", "a word that is not a request line", b"hello\r\n\r\n", BAD),

    # RFC 9112 §2.3 and RFC 9110 §2.5. The version is case-sensitive, has one digit each side
    # of the dot, and a higher minor is read as HTTP/1.1. Another major gets 505 with a text.
    ("9112 §2.3", "HTTP/1.1 spelled in lower case", get(version=b"http/1.1"), BAD),
    ("9112 §2.3", "a version with two minor digits", get(version=b"HTTP/1.10"), BAD),
    ("9112 §2.3", "a version with two major digits", get(version=b"HTTP/01.1"), BAD),
    ("9112 §2.3", "a request line with no version", b"GET /\r\nHost: x\r\n\r\n", BAD),
    ("9110 §2.5", "HTTP/1.9 is read as HTTP/1.1 and keeps the connection", get(version=b"HTTP/1.9"), SERVED),
    ("9110 §2.5", "a chunked POST under HTTP/1.2", post(b"Transfer-Encoding: chunked\r\n", CHUNKS).replace(b"HTTP/1.1", b"HTTP/1.2", 1), ECHO),
    ("9110 §15.6.6", "HTTP/2.0 gets 505 with a text", get(version=b"HTTP/2.0"), [(505, Text)]),
    ("9110 §15.6.6", "HTTP/0.9 gets 505 with a text", get(version=b"HTTP/0.9"), [(505, Text)]),

    # RFC 9112 §3. One space each side of the target. We do not take the lenient reading.
    ("9112 §3", "two spaces after the method", b"GET  / HTTP/1.1\r\nHost: x\r\n\r\n", BAD),
    ("9112 §3", "two spaces before the version", b"GET /  HTTP/1.1\r\nHost: x\r\n\r\n", BAD),
    ("9112 §3", "a tab after the method", b"GET\t/ HTTP/1.1\r\nHost: x\r\n\r\n", BAD),
    ("9112 §3", "a space after the version", b"GET / HTTP/1.1 \r\nHost: x\r\n\r\n", BAD),
    ("9112 §3", "a space before the method", b" GET / HTTP/1.1\r\nHost: x\r\n\r\n", BAD),
    ("9112 §3", "a request line of 8000 bytes", line(8000), SERVED),
    ("9112 §3", "a request line of 8192 bytes", line(8192), SERVED),
    # RFC 9112 §3.1. The method is case-sensitive, so "get" is not GET. The example
    # application has no such method and answers 404 itself.
    ("9112 §3.1", "get in lower case is not GET", get(method=b"get"), [(404, MISSING), (200, HELLO)]),
    ("9112 §3.1", "a method with a byte that is not a token", get(method=b"G(T"), BAD),

    # RFC 9112 §3.2. No white space in a target. One valid Host in an HTTP/1.1 request.
    ("9112 §3.2", "a space inside the target", get(target=b"/a b"), BAD),
    ("9112 §3.2", "a fragment in the target", get(target=b"/#" + MARK), BAD),
    ("9112 §3.2", "the same Host twice", get(host=b"Host: x\r\nHost: x\r\n"), BAD),
    ("9112 §3.2", "two different Hosts", get(host=b"Host: x\r\nhost: y\r\n"), BAD),
    ("9112 §3.2", "HTTP/1.2 without Host", get(version=b"HTTP/1.2", host=b""), BAD),
    ("9112 §3.2", "two Hosts under HTTP/1.0", b"GET / HTTP/1.0\r\nHost: x\r\nHost: y\r\n\r\n", BAD),
    ("9112 §3.2", "an invalid Host under HTTP/1.0", b"GET / HTTP/1.0\r\nHost: x y\r\n\r\n", BAD),
    # Stricter than the text, which lets a client send an empty Host. See spec/TARGETS.md.
    ("9112 §3.2", "an empty Host", get(host=b"Host:\r\n"), BAD),
    ("9112 §3.2", "two hosts in one Host field", get(host=b"Host: x, y\r\n"), BAD),
    ("9112 §3.2", "a space inside Host", get(host=b"Host: x y\r\n"), BAD),
    ("9112 §3.2", "a byte above 127 in Host", get(host=b"Host: \xe9\r\n"), BAD),
    ("9112 §3.2", "userinfo in Host", get(host=b"Host: u@x\r\n"), BAD),
    ("9112 §3.2", "a path in Host", get(host=b"Host: x/y\r\n"), BAD),
    ("9112 §3.2", "a port above 65535 in Host", get(host=b"Host: x:65536\r\n"), BAD),
    ("9112 §3.2", "a port that is not a number in Host", get(host=b"Host: x:8o\r\n"), BAD),
    ("9112 §3.2", "Host with a port", get(host=b"Host: x:8080\r\n"), SERVED),
    ("9112 §3.2", "Host with an empty port", get(host=b"Host: x:\r\n"), SERVED),
    ("9112 §3.2", "an IPv6 literal in Host", get(host=b"Host: [::1]:80\r\n"), SERVED),
    ("9112 §3.2", "an IPv6 literal that does not close", get(host=b"Host: [::1\r\n"), BAD),
    # RFC 9112 §3.2.1 to §3.2.4. The four forms of a target, each with its own methods.
    ("9112 §3.2.1", "a target that is not a path", get(target=b"x"), BAD),
    ("9112 §3.2.2", "an absolute target", get(target=b"http://x/"), SERVED),
    ("9112 §3.2.2", "an absolute target and a different Host", get(target=b"http://example.org/", host=b"Host: other.example\r\n"), SERVED),
    ("9112 §3.2.2", "an absolute target and no Host", get(target=b"http://x/", host=b""), BAD),
    ("9112 §3.2.2", "an absolute target and an invalid Host", get(target=b"http://x/", host=b"Host: x y\r\n"), BAD),
    ("9112 §3.2.2", "an absolute target with userinfo", get(target=b"http://u@x/"), BAD),
    # RFC 9110 §7.4. An https target is refused on a connection that is not secured, unless a
    # trusted gateway sent it. The servers cannot tell. More forms in targets.py.
    ("9110 §7.4", "an https target on a cleartext connection", get(target=b"https://x/"), [(421, None)]),
    ("9112 §3.2.3", "host and port as the target of a GET", get(target=b"x:80"), BAD),
    ("9112 §3.2.3", "CONNECT with a path as its target", get(method=b"CONNECT"), BAD),
    ("9112 §3.2.4", "an asterisk as the target of a GET", get(target=b"*"), BAD),
    # The asterisk with OPTIONS is a valid target. The example application has no such route.
    ("9112 §3.2.4", "an asterisk as the target of OPTIONS", get(target=b"*", method=b"OPTIONS"), [(404, MISSING), (200, HELLO)]),
    # RFC 9110 §9.3.6. These examples name no tunnel destination, so CONNECT is not implemented.
    # A missing, empty or oversized port is refused before that.
    ("9110 §9.3.6", "CONNECT with no tunnel configured", get(method=b"CONNECT", target=b"x:443", host=b"Host: x:443\r\n"), [(501, None)]),
    ("9110 §9.3.6", "CONNECT with an empty port and no tunnel", get(method=b"CONNECT", target=b"x:", host=b"Host: x:\r\n"), BAD),
    ("9110 §9.3.6", "CONNECT with no port and no tunnel", get(method=b"CONNECT", target=b"x", host=b"Host: x\r\n"), BAD),

    # RFC 9112 §5.1. No white space between a field name and the colon.
    ("9112 §5.1", "a tab before the colon", get(b"X-A\t: 1\r\n"), BAD),
    ("9112 §5.1", "a field line with no colon", get(b"X-A 1\r\n"), BAD),
    ("9112 §5.1", "no space after the colon", get(host=b"Host:x\r\n"), SERVED),
    ("9112 §5.1", "spaces and tabs around a value", get(host=b"Host: \t x \t \r\n"), SERVED),

    # RFC 9112 §6.1. A Transfer-Encoding from an HTTP/1.0 client is faulty framing, also
    # with a length beside it.
    ("9112 §6.1", "HTTP/1.0 with Transfer-Encoding and a length",
     b"POST /echo HTTP/1.0\r\nTransfer-Encoding: chunked\r\nContent-Length: 15\r\n\r\n" + CHUNKS, BAD),

    # RFC 9112 §6.3. Framing does not depend on the method. A request with neither field
    # has no body, so the next byte starts the next request.
    ("9112 §6.3", "a POST with neither length nor coding has no body", post(b""), [(200, b""), (200, HELLO)]),
    ("9112 §6.3", "a GET with a length is read to its end", get(b"Content-Length: 5\r\n") + BODY, SERVED),
    ("9112 §6.3", "a GET with a chunked body is read to its end", get(b"Transfer-Encoding: chunked\r\n") + CHUNKS, SERVED),
    ("9112 §6.3", "a HEAD with a length is read to its end", get(b"Content-Length: 5\r\n", method=b"HEAD") + BODY, [(200, Head(12)), (200, HELLO)]),
    ("9112 §6.3", "a length of zero", post(b"Content-Length: 0\r\n"), [(200, b""), (200, HELLO)]),
    ("9112 §6.3", "an empty Content-Length", post(b"Content-Length:\r\n", BODY), BAD),
    # RFC 9110 §8.6. A length too large to count must not wrap to a small one.
    ("9110 §8.6", "a length of 2^64 + 5", post(b"Content-Length: 18446744073709551621\r\n", BODY), [(413, None)]),
    ("9110 §8.6", "a length of 2^32 + 5", post(b"Content-Length: 4294967301\r\n", BODY), [(413, None)]),
    ("9110 §8.6", "a length of 40 digits", post(b"Content-Length: " + b"9" * 40 + b"\r\n", BODY), [(413, None)]),
    ("9110 §8.6", "a length of 5 with 40 leading zeros", post(b"Content-Length: " + b"0" * 40 + b"5\r\n", BODY), ECHO),
    ("9110 §8.6", "HEAD gets the length of GET and no content", get(method=b"HEAD"), [(200, Head(12)), (200, HELLO)]),

    # RFC 9112 §7.1. Chunk sizes are hexadecimal in either case. The last chunk is any run of zeros.
    ("9112 §7.1", "chunk sizes in both cases of hex",
     post(b"Transfer-Encoding: chunked\r\n", b"a\r\n0123456789\r\nB\r\n0123456789a\r\n0\r\n\r\n"), [(200, b"01234567890123456789a"), (200, HELLO)]),
    ("9112 §7.1", "a last chunk spelled 000", post(b"Transfer-Encoding: chunked\r\n", b"5\r\n01234\r\n000\r\n\r\n"), ECHO),
    ("9112 §7.1", "a chunk size with 0x in front", post(b"Transfer-Encoding: chunked\r\n", b"0x5\r\n01234\r\n0\r\n\r\n"), BAD),
    ("9112 §7.1", "an empty chunk size line", post(b"Transfer-Encoding: chunked\r\n", b"\r\n01234\r\n0\r\n\r\n"), BAD),

    # RFC 9112 §7.2. gzip and the other compression codings have no parameters.
    ("9112 §7.2", "a parameter on gzip before chunked", post(b"Transfer-Encoding: gzip;q=1, chunked\r\n", CHUNKS), [(501, None)]),

    # RFC 9110 §5.3. Nothing is applied before the whole head has arrived.
    ("9110 §5.3", "no reply before the empty line", [b"GET / HTTP/1.1\r\nHost: x\r\n", QUIET, b"\r\n" + NEXT], SERVED),
    ("9110 §5.3", "no reply before the last LF", [b"GET / HTTP/1.1\r\nHost: x\r\n\r", QUIET, b"\n" + NEXT], SERVED),
    ("9110 §5.3", "a bad field after a good request line and Host", get(b"X-A: 1\r\nBad " + MARK + b": 1\r\n"), BAD),

    # RFC 9112 §8 and §9.6. A half-close does not end a request and does not cancel a reply.
    ("9112 §9.6", "the client half-closes after a complete request", [get(), EOF], ALONE),
    ("9112 §9.6", "the client half-closes after two requests", [get() + post(b"Content-Length: 5\r\n", BODY), EOF], [(200, HELLO), (200, BODY)]),
    ("9112 §8", "the client stops inside a field line", [b"GET / HTTP/1.1\r\nHost: x\r\nX-A: " + MARK, EOF], BAD),
    ("9112 §8", "the client stops before the empty line", [b"GET / HTTP/1.1\r\nHost: x\r\n", EOF], BAD),

    # RFC 9112 §9.3.2. Replies come in the order of the requests.
    ("9112 §9.3.2", "three pipelined requests are answered in order",
     post(b"Content-Length: 3\r\n", b"one") + post(b"Transfer-Encoding: chunked\r\n", b"3\r\ntwo\r\n0\r\n\r\n") + get(target=b"/missing"),
     [(200, b"one"), (200, b"two"), (404, MISSING), (200, HELLO)]),

    # RFC 9112 §9.6 and RFC 9110 §7.6.1. A close option ends the connection after the
    # reply, in any case, among other options and on any Connection line.
    ("9112 §9.6", "Connection: close", get(b"Connection: close\r\n"), ALONE),
    ("9110 §7.6.1", "Connection: CLOSE in capitals", get(b"Connection: CLOSE\r\n"), ALONE),
    ("9110 §7.6.1", "close after another option", get(b"Connection: keep-alive, close\r\n"), ALONE),
    ("9110 §7.6.1", "close on a second Connection line", get(b"Connection: x\r\nConnection: close\r\n"), ALONE),
    ("9110 §7.6.1", "close with a tab and no space", get(b"Connection:\tx,close\r\n"), ALONE),
    ("9110 §5.6.1", "close between empty list elements", get(b"Connection: , close ,\r\n"), ALONE),
    # A reasonable number of empty elements is ignored. Ours is 16 for a field name.
    ("9110 §5.6.1", "close after 16 empty list elements", get(b"Connection: " + b"," * 16 + b"close\r\n"), ALONE),
    ("9110 §5.6.1", "close after 17 empty list elements", get(b"Connection: " + b"," * 17 + b"close\r\n"), BAD),
    ("9110 §7.6.1", "an option that only starts with close", get(b"Connection: closed\r\n"), SERVED),
    ("9110 §7.6.1", "an option that only ends with close", get(b"Connection: xclose\r\n"), SERVED),
    ("9112 §9.6", "close on a request that gets a 404", get(b"Connection: close\r\n", target=b"/missing"), [(404, MISSING)]),
    ("9112 §9.3", "keep-alive on HTTP/1.1 changes nothing", get(b"Connection: keep-alive\r\n"), SERVED),

    # RFC 9110 §10.1.1. The expectation is case-insensitive. The server answers the head at
    # once: 100 when it will take the content, or a final reply with a close.
    ("9110 §10.1.1", "100-continue in capitals",
     [post(b"Expect: 100-CONTINUE\r\nContent-Length: 5\r\n"), CONTINUE, BODY + NEXT], ECHO),
    ("9110 §10.1.1", "100-continue with a chunked body",
     [post(b"Expect: 100-continue\r\nTransfer-Encoding: chunked\r\n"), CONTINUE, CHUNKS + NEXT], ECHO),
    ("9110 §10.1.1", "100-continue with a length over the limit",
     [post(b"Expect: 100-continue\r\nContent-Length: 99999999999\r\n")], [(413, None)]),
    ("9110 §10.1.1", "100-continue beside an expectation we do not support",
     [post(b"Expect: 100-continue, " + MARK + b"\r\nContent-Length: 5\r\n")], [(417, None)]),
    ("9110 §10.1.1", "100-continue with no content gets no 100", get(b"Expect: 100-continue\r\n"), SERVED),
    ("9110 §5.6.1", "100-continue between empty list elements",
     [post(b"Expect: , 100-continue ,\r\nContent-Length: 5\r\n"), CONTINUE, BODY + NEXT], ECHO),
    # RFC 9112 §7.4. A client must not name chunked in TE. We refuse one that does.
    ("9112 §7.4", "chunked named in TE", get(b"TE: chunked\r\n"), BAD),
    ("9112 §7.4", "TE without its connection option changes nothing", get(b"TE: trailers\r\n"), SERVED),
    # RFC 9110 §7.8. An Upgrade from an HTTP/1.0 client is ignored. A server may ignore any.
    ("9110 §7.8", "Upgrade on HTTP/1.0 is ignored",
     b"GET / HTTP/1.0\r\nHost: x\r\nConnection: Upgrade\r\nUpgrade: totally-made-up/1.0\r\n\r\n", ALONE),
    ("9110 §7.8", "Upgrade without its connection option", get(b"Upgrade: totally-made-up/1.0\r\n"), SERVED),
]

# Requirements the three servers do not meet: (section, what, request, the answer the RFC
# asks for, the answer all three give today, the issue). The test requires today's answer,
# so the row must move to CASES when the servers change.
GAPS = [
    # RFC 9112 §3: 414 for a target too long to parse, 501 for a method too long. Both get 400.
    ("9112 §3", "a request line of 8193 bytes", line(8193), [(414, None)], BAD, 133),
    ("9112 §3", "a method longer than a line", get(method=b"M" * 9000), [(501, None)], BAD, 133),
]

PING = b"ping\x00\xff"
PORT = b"{port}"
OFFER = b"Connection: Upgrade\r\nUpgrade: fixture/1\r\n"


def tunnel(target=b"localhost:" + PORT, fields=b"", version=b"HTTP/1.1"):
    return b"CONNECT " + target + b" " + version + b"\r\nHost: " + target + b"\r\n" + fields + b"\r\n"


# (section, what, request, status). Sent to the handler test application started with
# --server-handoff: it accepts the protocol fixture/1 at /handoff and a CONNECT to its own
# port, and echoes what follows. After 101 or a 2xx to CONNECT the bytes after the head
# must be exactly the echo of PING. Any other status must come alone, with nothing echoed.
SWITCHES = [
    # RFC 9110 §§7.8 and 15.2.2. A 101 names the protocol in Upgrade and lists Upgrade in Connection.
    ("9110 §7.8", "an offered protocol gets 101 with Upgrade and its connection option", get(OFFER, target=b"/handoff"), 101),
    ("9110 §7.8", "the offer in capitals, after another protocol",
     get(b"Connection: keep-alive, UPGRADE\r\nUpgrade: other/2, FIXTURE/1\r\n", target=b"/handoff"), 101),
    ("9110 §7.8", "a protocol the client did not offer never gets 101", get(b"Connection: Upgrade\r\nUpgrade: other/1\r\n", target=b"/handoff"), 404),
    ("9110 §7.8", "an offer without its connection option never gets 101", get(b"Upgrade: fixture/1\r\n", target=b"/handoff"), 404),
    ("9110 §7.8", "an offer on HTTP/1.0 never gets 101", get(OFFER, target=b"/handoff", version=b"HTTP/1.0"), 404),
    ("9110 §7.8", "an offer with 100-continue never gets 101", get(OFFER + b"Expect: 100-continue\r\n", target=b"/handoff"), 404),
    # RFC 9110 §9.3.6 and RFC 9112 §6.1. A 2xx to CONNECT has no length and no coding.
    ("9110 §9.3.6", "a 2xx to CONNECT has no length and no coding", tunnel(), 200),
    ("9110 §9.3.6", "CONNECT with an empty port", tunnel(b"localhost:"), 400),
    ("9110 §9.3.6", "CONNECT with no port", tunnel(b"localhost"), 400),
    ("9110 §9.3.6", "CONNECT to a port above 65535", tunnel(b"localhost:65536"), 400),
    ("9110 §9.3.6", "CONNECT to a destination that is not allowed", tunnel(b"localhost:1"), 403),
    ("9110 §9.3.6", "CONNECT with a length", tunnel(fields=b"Content-Length: 4\r\n"), 400),
    ("9110 §9.3.6", "CONNECT under HTTP/1.0", tunnel(version=b"HTTP/1.0"), 400),
]

# Cases that need a handler: (section, what, target, check of the reply).
# RFC 9110 §7.8: a 426 must carry Upgrade. The library writes it from the configured
# protocol (upgrade_required.py). This listener has none, so there is no valid 426.
HANDLER_CASES = [
    ("9110 §7.8", "a handler's 426 with no protocol configured becomes a 500", b"/426",
     lambda reply: reply.status == 500 and not reply.values(b"upgrade")),
    ("9110 §7.8", "a handler that adds Upgrade gets a 500", b"/name/Upgrade",
     lambda reply: reply.status == 500 and not reply.values(b"upgrade")),
]

IMF = re.compile(rb"(Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4} \d{2}:\d{2}:\d{2} GMT")
TOKEN = re.compile(rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
STATUS = re.compile(rb"HTTP/1\.1 [1-5]\d\d [\t -~\x80-\xff]*")


class Reply:
    def __init__(self, status, raw_line, lines, body):
        self.status, self.line, self.lines, self.body = status, raw_line, lines, body

    def values(self, name):
        return [value.strip(b" \t") for field, _, value in (item.partition(b":") for item in self.lines) if field.lower() == name]


def rule_status_line(reply):
    """RFC 9112 §4 and RFC 9110 §2.5. HTTP/1.1, a space, three digits and a space, also with no reason."""
    assert STATUS.fullmatch(reply.line), f"status line {reply.line!r}"


def rule_field_lines(reply):
    """RFC 9112 §§2.2, 5.1 and 5.2. A name that is a token, a colon with no space before it, no bare CR, no fold."""
    for item in reply.lines:
        name, colon, value = item.partition(b":")
        assert colon and TOKEN.fullmatch(name), f"field line {item!r}"
        assert not re.search(rb"[\x00-\x08\x0a-\x1f\x7f]", value), f"control byte in field line {item!r}"


def rule_no_repeats(reply):
    """RFC 9110 §5.3. No field name twice. None of these replies has a list to spread over lines."""
    names = [item.partition(b":")[0].lower() for item in reply.lines]
    assert len(set(names)) == len(names), f"repeated field in {names!r}"


def rule_one_framing(reply):
    """RFC 9112 §6.2 and §6.3. Never a length beside a transfer coding, and no repeated length."""
    lengths, codings = reply.values(b"content-length"), reply.values(b"transfer-encoding")
    assert not (lengths and codings), "a length beside a transfer coding"
    assert len(lengths) <= 1 and all(value.isdigit() for value in lengths), f"lengths {lengths!r}"


def rule_interim(reply):
    """RFC 9112 §6.1 and RFC 9110 §8.6. A 1xx or 204 reply has neither a length nor a transfer coding."""
    if reply.status < 200 or reply.status == 204:
        assert not reply.values(b"content-length") and not reply.values(b"transfer-encoding"), f"framing fields in a {reply.status}"


def rule_date(reply):
    """RFC 9110 §§5.6.7 and 6.6.1. One Date, in the fixed format and current, on every 2xx, 3xx and 4xx reply."""
    dates = reply.values(b"date")
    if 200 <= reply.status < 500:
        assert len(dates) == 1, f"{len(dates)} Date fields in a {reply.status}"
    assert all(IMF.fullmatch(value) for value in dates), f"Date {dates!r}"
    for value in dates:
        age = time.time() - parsedate_to_datetime(value.decode("ascii")).timestamp()
        assert -5 < age < 60, f"Date {value!r} is {age:.0f} s old"


def rule_length(reply):
    """RFC 9112 §6.3. A reply with content from these examples says how long it is."""
    if reply.status >= 200 and reply.status not in (204, 304):
        assert len(reply.values(b"content-length")) == 1, "a final reply with no length"


def rule_close(finals, steps):
    """RFC 9112 §9.6. The server closed after the last reply, so that reply says so. A client
    that stopped sending first is the one exception: the server only followed it."""
    if EOF not in steps:
        assert [value.lower() for value in finals[-1].values(b"connection")] == [b"close"], "the last reply does not announce the close"
    for reply in finals[:-1]:
        assert b"close" not in [value.lower() for value in reply.values(b"connection")], "a reply after one that announced a close"


RULES = {rule.__name__[5:].replace("_", " "): rule for rule in
         (rule_status_line, rule_field_lines, rule_no_repeats, rule_one_framing, rule_interim, rule_date, rule_length)}
# Checked once on each whole exchange.
ENDINGS = {"close announced": rule_close}

# One reply that breaks each rule, for --self-test.
NOW = formatdate(usegmt=True).encode("ascii")
OK_HEAD = b"HTTP/1.1 200 OK\r\nDate: " + NOW + b"\r\nContent-Length: 0\r\n\r\n"
BROKEN = {
    "status line": [OK_HEAD.replace(b"HTTP/1.1 200 OK", b"HTTP/1.1 200"), OK_HEAD.replace(b"HTTP/1.1", b"HTTP/1.0"),
                    OK_HEAD.replace(b"200 OK", b"20 OK")],
    "field lines": [OK_HEAD.replace(b"Content-Length:", b"Content-Length :"), OK_HEAD.replace(b"Content-Length: 0", b"X-A: a\rb\r\nContent-Length: 0"),
                    OK_HEAD.replace(b"Content-Length: 0", b"X-A: a\r\n b\r\nContent-Length: 0")],
    "no repeats": [OK_HEAD.replace(b"Content-Length: 0", b"X-A: 1\r\nx-a: 2\r\nContent-Length: 0")],
    "one framing": [OK_HEAD.replace(b"Content-Length: 0", b"Content-Length: 0\r\nTransfer-Encoding: chunked"),
                    OK_HEAD.replace(b"Content-Length: 0", b"Content-Length: 0\r\nContent-Length: 0")],
    "interim": [b"HTTP/1.1 100 Continue\r\nContent-Length: 0\r\n\r\n" + OK_HEAD, OK_HEAD.replace(b"200 OK", b"204 No Content")],
    "date": [OK_HEAD.replace(b"Date: " + NOW + b"\r\n", b""), OK_HEAD.replace(NOW, b"Friday, 25-Dec-26 18:00:00 GMT"),
             OK_HEAD.replace(NOW, b"Thu, 01 Jan 2026 00:00:00 GMT"), OK_HEAD.replace(b"Date:", b"Date: " + NOW + b"\r\nDate:")],
    "length": [OK_HEAD.replace(b"Content-Length: 0\r\n", b"")],
}


def converse(port, steps):
    """Run the steps and return everything the server sent until it closed."""
    received = b""
    with socket.create_connection(("127.0.0.1", port), 5) as peer:
        for step in steps:
            if step == QUIET:
                peer.settimeout(QUIET_SECONDS)
                try:
                    early = peer.recv(65536)
                except socket.timeout:
                    continue
                except ConnectionResetError:
                    early = b""
                raise AssertionError("answered or closed before the request was complete: " + repr(early[:40]))
            if step == EOF:
                peer.shutdown(socket.SHUT_WR)
                continue
            if step == CONTINUE:
                peer.settimeout(5)
                interim = b""
                try:
                    while not interim.endswith(b"\r\n\r\n"):
                        byte = peer.recv(1)
                        assert byte, "closed where 100 Continue belongs: " + repr(interim[:40])
                        interim += byte
                except socket.timeout:
                    raise AssertionError("no 100 Continue in 5 s: " + repr(interim[:40])) from None
                assert interim.startswith(b"HTTP/1.1 100 "), "expected 100 Continue, got " + repr(interim[:40])
                received += interim
                # The 100 comes alone. The final reply must wait for the content.
                peer.settimeout(QUIET_SECONDS)
                try:
                    early = peer.recv(65536)
                except socket.timeout:
                    continue
                raise AssertionError("more than a 100 before the content was sent: " + repr(early[:40]))
            try:
                peer.sendall(step)
            except OSError:
                pass  # The server may refuse and close before a long request is sent.
        peer.settimeout(5)
        try:
            while chunk := peer.recv(65536):
                received += chunk
        except ConnectionResetError:
            pass
        except socket.timeout:
            raise AssertionError("no reply and no close in 5 s") from None
    return received


def replies(received, bodiless=()):
    """Split what the server sent into replies. The finals at the indexes in bodiless answer a HEAD."""
    found, at, finals = [], 0, 0
    while at < len(received):
        end = received.find(b"\r\n\r\n", at)
        assert end >= 0, f"a reply head that does not end: {received[at:at + 40]!r}"
        first, *lines = received[at:end].split(b"\r\n")
        assert re.match(rb"HTTP/1\.[01] \d{3}", first), f"not a status line: {first[:40]!r}"
        reply = Reply(int(first[9:12]), first, lines, b"")
        at = end + 4
        if reply.status >= 200:
            lengths = reply.values(b"content-length")
            if finals not in bodiless and reply.status not in (204, 304) and lengths and lengths[0].isdigit():
                size = int(lengths[0])
                reply.body = received[at:at + size]
                assert len(reply.body) == size, "a reply shorter than its length"
                at += size
            finals += 1
        found.append(reply)
    return found


def judge(got, expected, steps, received):
    """Compare parsed replies with the expected (status, body) list and apply every rule."""
    finals = [reply for reply in got if reply.status >= 200]
    shown = ", ".join(str(reply.status) for reply in got)
    assert finals, "closed without a reply"
    assert len(finals) == len(expected), f"{len(finals)} final replies ({shown}), expected {len(expected)}"
    assert len(got) - len(finals) == steps.count(CONTINUE), f"interim replies that were not asked for ({shown})"
    assert MARK not in received, "a reply repeats request bytes"
    for reply in got:
        for name, rule in RULES.items():
            try:
                rule(reply)
            except AssertionError as error:
                raise AssertionError(f"rule '{name}': {error}") from None
    for reply, (status, content) in zip(finals, expected):
        assert reply.status == status, f"status {reply.status}, expected {status} ({shown})"
        if content is None:
            assert reply.body == b"", f"the error reply has a body of {len(reply.body)} bytes"
            assert reply is finals[-1], "a reply after a refusal"
        elif content is Text:
            assert reply.body.strip(), "no text in the reply"
        elif isinstance(content, Head):
            assert reply.values(b"content-length") == [b"%d" % content.length] and reply.body == b"", "HEAD reply"
        else:
            assert reply.body == content, f"body {reply.body[:40]!r}"
    for name, rule in ENDINGS.items():
        try:
            rule(finals, steps)
        except AssertionError as error:
            raise AssertionError(f"rule '{name}': {error}") from None


def run_case(port, request, expected):
    steps = [request + NEXT] if isinstance(request, bytes) else request
    start = time.monotonic()
    received = converse(port, steps)
    took = time.monotonic() - start
    assert took < 3, f"took {took:.1f} s"
    bodiless = [index for index, (_, content) in enumerate(expected) if isinstance(content, Head)]
    judge(replies(received, bodiless), expected, steps, received)


# The handler test applications in switching mode, on ports of their own.
SWITCH_PORTS = {"csharp": 18136, "blood": 18137, "rattle": 18138}


def switch_case(port, request, status):
    """Send one request, PING after it when a switch is expected, and stop sending."""
    switched = status in (101, 200)
    with socket.create_connection(("127.0.0.1", port), 5) as peer:
        peer.settimeout(5)
        peer.sendall(request.replace(PORT, b"%d" % port) + (PING if switched else b""))
        peer.shutdown(socket.SHUT_WR)
        received = b""
        try:
            while chunk := peer.recv(65536):
                received += chunk
        except socket.timeout:
            raise AssertionError("no close in 5 s") from None
    head, end, rest = received.partition(b"\r\n\r\n")
    assert end, f"no reply head: {received[:40]!r}"
    first, *lines = head.split(b"\r\n")
    reply = Reply(int(first[9:12]), first, lines, b"")
    assert reply.status == status, f"status {reply.status}, expected {status}"
    for name, rule in RULES.items():
        if name == "length" and switched:
            continue  # After a switch the bytes are not HTTP content.
        try:
            rule(reply)
        except AssertionError as error:
            raise AssertionError(f"rule '{name}': {error}") from None
    if switched:
        assert not reply.values(b"content-length") and not reply.values(b"transfer-encoding"), "a length or coding in a switching reply"
        if status == 101:
            assert reply.values(b"upgrade") == [b"fixture/1"], f"Upgrade {reply.values(b'upgrade')!r}"
            assert [value.lower() for value in reply.values(b"connection")] == [b"upgrade"], f"Connection {reply.values(b'connection')!r}"
        assert rest == PING, f"after the head {rest[:40]!r}, expected the echo"
    else:
        assert not reply.values(b"upgrade"), "an Upgrade field in a reply that did not switch"
        assert rest == b"" and reply.values(b"content-length") == [b"0"], f"after the refusal {rest[:40]!r}"


def handler_case(port, target):
    received = converse(port, [b"GET " + target + b" HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"])
    got = replies(received)
    assert len(got) == 1, f"{len(got)} replies"
    return got[0]


def record(name):
    """Print what a server answers, without judging."""
    command, port = EXAMPLES[name]
    with server(command + [str(port)], port):
        for section, what, request, expected in CASES + [gap[:4] for gap in GAPS]:
            steps = [request + NEXT] if isinstance(request, bytes) else request
            try:
                received = converse(port, steps)
                got = replies(received, [index for index, (_, content) in enumerate(expected) if isinstance(content, Head)])
                shown = " | ".join(f"{reply.status} {reply.body[:24]!r} {b','.join(reply.values(b'connection')).decode()}" for reply in got)
            except AssertionError as error:
                shown = f"ERROR {error}"
            print(f"{name:7} {section:14} {what}: {shown}", flush=True)
    command, port = APPS[name][0], SWITCH_PORTS[name]
    with server(command + ["--server-handoff", str(port)], port):
        for section, what, request, status in SWITCHES:
            try:
                switch_case(port, request, status)
                shown = f"{status} as expected"
            except AssertionError as error:
                shown = f"ERROR {error}"
            print(f"{name:7} {section:14} {what}: {shown}", flush=True)
    command, port = APPS[name]
    with server(command + [str(port)], port):
        for section, what, target, accept in HANDLER_CASES:
            reply = handler_case(port, target)
            print(f"{name:7} {section:14} {what}: {reply.status} {reply.lines}", flush=True)


def check(name):
    command, port = EXAMPLES[name]
    failures = []
    with server(command + [str(port)], port):
        for section, what, request, expected in CASES:
            try:
                run_case(port, request, expected)
            except AssertionError as error:
                failures.append(f"{name}, RFC {section}, {what}: {error}")
        for section, what, request, wanted, today, issue in GAPS:
            try:
                run_case(port, request, today)
            except AssertionError as error:
                failures.append(f"{name}, RFC {section}, {what}: no longer the answer recorded in #{issue}: {error}")
        try:
            run_case(port, b"", ALONE)
        except (AssertionError, OSError) as error:
            failures.append(f"{name}: no reply after the cases: {error}")
    command, port = APPS[name][0], SWITCH_PORTS[name]
    with server(command + ["--server-handoff", str(port)], port):
        for section, what, request, status in SWITCHES:
            try:
                switch_case(port, request, status)
            except (AssertionError, OSError) as error:
                failures.append(f"{name}, RFC {section}, {what}: {error}")
    command, port = APPS[name]
    with server(command + [str(port)], port):
        for section, what, target, accept in HANDLER_CASES:
            try:
                reply = handler_case(port, target)
                assert accept(reply), f"status {reply.status}, fields {reply.lines}"
            except (AssertionError, OSError) as error:
                failures.append(f"{name}, RFC {section}, {what}: {error}")
    assert not failures, "\n".join(failures)
    refused = sum(expected[-1][1] is None for _, _, _, expected in CASES)
    print(name, f"{len(CASES)} requests for {len({section for section, *_ in CASES})} sections: {refused} refused with one empty reply and a close,",
          f"{len(CASES) - refused} served. {len(SWITCHES)} Upgrade and CONNECT requests: {sum(status in (101, 200) for *_, status in SWITCHES)} switched and echoed.",
          f"{len(RULES)} rules held on every reply. {len(HANDLER_CASES)} handler replies were refused. {len(GAPS)} recorded gaps gave today's answer.", flush=True)


def self_test():
    """Each rule must refuse a reply that breaks it and accept a good one."""
    good = replies(OK_HEAD.replace(b"Content-Length", b"Connection: close\r\nContent-Length"))
    for reply in good:
        for rule in RULES.values():
            rule(reply)
    rule_close(good, [NEXT])
    assert set(BROKEN) == set(RULES), "a rule with no broken reply"
    refused = 0
    for name, samples in BROKEN.items():
        for sample in samples:
            try:
                for reply in replies(sample):
                    RULES[name](reply)
            except AssertionError:
                refused += 1
                continue
            raise AssertionError(f"rule '{name}' accepted {sample!r}")
    for finals in (replies(OK_HEAD), good + good):
        try:
            rule_close(finals, [NEXT])
        except AssertionError:
            refused += 1
            continue
        raise AssertionError("rule 'close announced' accepted a wrong ending")
    print(f"{len(RULES) + len(ENDINGS)} rules refused {refused} broken replies in all", flush=True)


def names():
    """Every name evidence/RFC9112.md may cite from this file."""
    return ({what for _, what, *_ in CASES} | {what for _, what, *_ in GAPS} | {what for _, what, *_ in SWITCHES}
            | {what for _, what, *_ in HANDLER_CASES} | set(RULES) | set(ENDINGS))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    arguments = [argument for argument in sys.argv[1:] if not argument.startswith("--")]
    if "--self-test" in sys.argv:
        self_test()
    elif "--record" in sys.argv:
        for name in arguments or EXAMPLES:
            record(name)
    else:
        every = [what for table in (CASES, GAPS, SWITCHES, HANDLER_CASES) for _, what, *_ in table]
        assert len(set(every)) == len(every), "two cases with one name"
        self_test()
        for name in arguments or EXAMPLES:
            check(name)
