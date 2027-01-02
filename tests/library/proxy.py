"""Check the proxy of the public libraries against the rules of spec/PROXY.md.

The test adapter is a server that forwards every request to one origin. This file is the
client on one side and the origin on the other. It compares whole messages, byte for byte
where the rule is about bytes, so a field that should be gone cannot hide under another name."""
from concurrent.futures import ThreadPoolExecutor
import errno
import os
import socket
import struct
import subprocess
import sys
import time

from tests.library.clients import STREAMING
from tests.library.duplex import kernel

TIMEOUT = 10
QUIET = 0.3  # How long to watch for something that must not happen.
VIA, FROM = "Via: 1.1 wirelab-test", "X-Forwarded-For: 192.0.2.7"
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
CASES = []


class End:
    """One side of a connection, with what was read and not used yet."""
    def __init__(self, peer):
        self.peer, self.data = peer, b""
        peer.settimeout(TIMEOUT)

    def send(self, data):
        self.peer.sendall(data)

    def more(self):
        part = self.peer.recv(1 << 16)
        assert part, f"closed too soon after {self.data[:200]!r}"
        self.data += part

    def head(self):
        while b"\r\n\r\n" not in self.data:
            self.more()
        head, self.data = self.data.split(b"\r\n\r\n", 1)
        return head.decode("latin-1").split("\r\n")

    def take(self, size):
        while len(self.data) < size:
            self.more()
        part, self.data = self.data[:size], self.data[size:]
        return part

    def chunks(self):
        body = b""
        while True:
            while b"\r\n" not in self.data:
                self.more()
            size, self.data = self.data.split(b"\r\n", 1)
            part = self.take(int(size, 16) + 2)
            assert part.endswith(b"\r\n"), part[-2:]
            if part == b"\r\n":
                return body
            body += part[:-2]

    def ended(self, wait=TIMEOUT):
        """Whether the peer closed. Bytes that come instead fail the case."""
        self.peer.settimeout(wait)
        try:
            data = self.data + self.peer.recv(1 << 16)
        except TimeoutError:
            assert not self.data, self.data[:200]
            return False
        except ConnectionResetError:
            return True
        finally:
            self.peer.settimeout(TIMEOUT)
        assert not data, f"sent {data[:200]!r}"
        return True


class Proxy:
    def __init__(self, command, most=1, exchange=3000, wait=500):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(TIMEOUT)
        self.ends = []
        run = [*command, "--proxy", str(self.listener.getsockname()[1]), str(most), str(exchange), str(wait)]
        for _ in range(5):  # Blood's picks a port that another program can take before it listens.
            self.process = subprocess.Popen(run, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            if port := self.process.stdout.readline():
                break
            self.process.communicate()
        self.port = int(port)

    def client(self, data=b""):
        end = End(socket.create_connection(("127.0.0.1", self.port)))
        end.send(data)
        self.ends.append(end)
        return end

    def origin(self):
        end = End(self.listener.accept()[0])
        self.ends.append(end)
        return end

    def untouched(self):
        self.listener.settimeout(QUIET)
        try:
            peer = self.listener.accept()[0]
        except TimeoutError:
            return
        finally:
            self.listener.settimeout(TIMEOUT)
        with peer:
            peer.settimeout(QUIET)
            try:
                raise AssertionError(f"the origin got {peer.recv(4096)!r}")
            except TimeoutError:
                raise AssertionError("connected to the origin") from None

    def close(self):
        for end in self.ends:
            end.peer.close()
        self.listener.close()
        self.process.stdin.close()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()


def case(name, **options):
    def add(run):
        CASES.append((name, run, options))
        return run
    return add


def get(target="/", *fields, method="GET", host="shop.example", version="1.1", body=b""):
    lines = [f"{method} {target} HTTP/{version}", *([f"Host: {host}"] if host else []), *fields]
    return "\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + body


def names(fields):
    return [(line.split(":", 1)[0].lower(), line.split(":", 1)[1].strip()) for line in fields]


def check_forwarded(p, origin, expected, start):
    """Compare all fields, ignoring name case and preserving the order of repeats."""
    first, *fields = origin.head()
    if start:
        assert first == start, f"{first!r}, expected {start!r}"
    want = names([f"Host: 127.0.0.1:{p.listener.getsockname()[1]}", *expected, VIA, FROM])
    assert sorted(names(fields)) == sorted(want), f"{fields}, expected {want}"
    # Fields of one name keep their order.
    for name in {name for name, _ in want}:
        assert [v for n, v in names(fields) if n == name] == [v for n, v in want if n == name], fields


def sent(p, data, *expected, start=None, reply=OK):
    """Send one request and compare the head that the origin gets, whatever the case of the names."""
    client = p.client(data)
    origin = p.origin()
    check_forwarded(p, origin, expected, start)
    if reply:
        origin.send(reply)
        assert status(client) == 200 and client.take(2) == b"ok"
    return client, origin


def status(client, *absent):
    first, *client.fields = client.head()
    for name in absent:
        assert name not in dict(names(client.fields)), client.fields
    return int(first.split(" ")[1])


def refused(p, data, code):
    client = p.client(data)
    assert (seen := status(client)) == code, f"{seen}, expected {code}"
    p.untouched()
    return client


# What goes to the origin.

@case("a plain request")
def plain(p):
    sent(p, get("/a?b=%2F&c", "Accept: text/plain", "Cookie: a=1"), "Accept: text/plain", "Cookie: a=1",
         start="GET /a?b=%2F&c HTTP/1.1")


@case("bytes of a target stay as they are")
def target_bytes(p):
    path = "/a%2fb//c;x=1/%C3%A9/%41/...?../%2e%2e&&=%"
    path = path[:-1]
    sent(p, get(path), start=f"GET {path} HTTP/1.1")


@case("the method keeps its case")
def method_case(p):
    sent(p, get(method="Get"), start="Get / HTTP/1.1")


@case("fields keep their values, repeats and order")
def order(p):
    sent(p, get("/", "X-B: 2", "X-A: 1", "X-B: 1", "X-Empty:", "X-B: 3"), "X-B: 2", "X-A: 1", "X-B: 1", "X-Empty:", "X-B: 3")


# RFC 9110 §5.6.7. Only an application with a reference clock can
# interpret the two-digit year. See spec/VALIDATORS.md for the cutoff.
HTTP_DATES = (
    "Sun, 06 Nov 1994 08:49:37 GMT",
    "Sunday, 06-Nov-94 08:49:37 GMT",
    "Sun Nov  6 08:49:37 1994",
    "Sunday, 01-Mar-76 12:34:56 GMT",
    "Monday, 01-Mar-76 12:34:57 GMT",
)


@case("the origin gets the original conditional dates")
def conditional_dates(p):
    client = p.client()
    origin = None
    for index, modified in enumerate((*HTTP_DATES, None)):
        # Different values make a swap observable. Finish with neither field.
        fields = [] if modified is None else [
            f"If-Modified-Since: {modified}",
            f"If-Unmodified-Since: {HTTP_DATES[index - 1]}",
        ]
        client.send(get("/", *fields))
        if origin is None:
            origin = p.origin()
        check_forwarded(p, origin, fields, "GET / HTTP/1.1")
        origin.send(OK)
        assert status(client) == 200 and client.take(2) == b"ok"


@case("the origin gets its own Host")
def host(p):
    sent(p, get(host="other.example:99"))


@case("an absolute target")
def absolute(p):
    sent(p, get("http://other.example/x?y"), start="GET /x?y HTTP/1.1")


@case("an absolute target without a path")
def absolute_empty(p):
    sent(p, get("http://other.example"), start="GET / HTTP/1.1")


@case("an absolute target with only a query")
def absolute_query(p):
    sent(p, get("http://other.example?y"), start="GET /?y HTTP/1.1")


@case("OPTIONS for the whole server")
def options_star(p):
    sent(p, get("http://other.example", method="OPTIONS"), start="OPTIONS * HTTP/1.1")


@case("a request of an HTTP/1.0 client")
def old_client(p):
    client, _ = sent(p, get(host=None, version="1.0"), start="GET / HTTP/1.1")
    assert client.ended()


@case("fields for one connection go")
def hop(p):
    sent(p, get("/", "Keep-Alive: timeout=5", "Proxy-Connection: keep-alive", "TE: trailers", "Connection: TE",
                "Proxy-Authorization: Basic YTpi", "Proxy-Authenticate: Basic", "Trailer: X-T", "HTTP2-Settings: AAAA"))


@case("an offer to switch goes")
def upgrade(p):
    sent(p, get("/", "Connection: Upgrade", "Upgrade: websocket", "Sec-WebSocket-Version: 13"), "Sec-WebSocket-Version: 13")


@case("fields that Connection names go")
def named(p):
    sent(p, get("/", "Connection: X-One , ,x-two", "X-One: 1", "X-Two: 2", "Connection: X-THREE", "x-three: 3", "X-Four: 4"), "X-Four: 4")


@case("a client cannot name our fields away")
def ours_stay(p):
    client = p.client(get("/user", "Connection: X-Forwarded-For, X-User, Via, Host, Content-Length"))
    origin = p.origin()
    _, *fields = origin.head()
    assert sorted(names(fields)) == sorted(names([f"Host: 127.0.0.1:{p.listener.getsockname()[1]}", VIA, FROM, "X-User: ada"])), fields
    origin.send(OK)
    assert status(client) == 200


@case("a client cannot fake our fields")
def fakes(p):
    sent(p, get("/", "X-Forwarded-For: 1.1.1.1", "x-forwarded-host: evil", "X-Forwarded-Anything: x", "Forwarded: for=1.1.1.1",
                "X-Real-IP: 1.1.1.1", "X-User: root"))


@case("a client cannot fake our fields with an underscore")
def underscores(p):
    sent(p, get("/", "X_Forwarded_For: 1.1.1.1", "X_Real_IP: 1.1.1.1", "X_User: root", "X_Other: stays"), "X_Other: stays")


@case("Via grows")
def via(p):
    client = p.client(get("/", "Via: 1.0 fred", "Via: 1.1 p.example (x)"))
    origin = p.origin()
    _, *fields = origin.head()
    assert [v for n, v in names(fields) if n == "via"] == ["1.0 fred, 1.1 p.example (x), 1.1 wirelab-test"], fields
    origin.send(OK)
    assert status(client) == 200


@case("Max-Forwards of OPTIONS goes down by one")
def forwards(p):
    sent(p, get("/", "Max-Forwards: 3", method="OPTIONS"), "Max-Forwards: 2")


@case("Max-Forwards of OPTIONS has a limit")
def forwards_cap(p):
    sent(p, get("/", "Max-Forwards: 99999999999999999999", method="OPTIONS"), "Max-Forwards: 10")


@case("Max-Forwards of another method stays")
def forwards_get(p):
    sent(p, get("/", "Max-Forwards: 0"), "Max-Forwards: 0")


# What never gets there.

for label, data, code in [
    ("CONNECT is refused", get("shop.example:443", method="CONNECT", host="shop.example:443"), 501),
    ("TRACE is refused", get(method="TRACE"), 405),
    ("a loop is refused", get("/", "Via: 1.1 a, 1.1 WireLab-Test"), 508),
    ("a loop that Connection hides is refused", get("/", "Via: 1.1 wirelab-test", "Connection: Via"), 508),
    ("Max-Forwards of OPTIONS ends here", get("/", "Max-Forwards: 0", method="OPTIONS"), 200),
    ("two values of Max-Forwards", get("/", "Max-Forwards: 1", "Max-Forwards: 5", method="OPTIONS"), 400),
    ("Max-Forwards that is no number", get("/", "Max-Forwards: -1", method="OPTIONS"), 400),
    ("a parent segment", get("/a/../b"), 400),
    ("a last parent segment", get("/a/.."), 400),
    ("a dot segment", get("/a/./b"), 400),
    ("an encoded parent segment", get("/a/%2E%2e/b"), 400),
    ("a half encoded parent segment", get("/a/.%2e?x"), 400),
    ("a parent segment in an absolute target", get("http://a.example/a/../b"), 400),
    ("two lengths", get("/", "Content-Length: 1", "Content-Length: 2", method="POST", body=b"ab"), 400),
    ("a length and chunks", get("/", "Content-Length: 5", "Transfer-Encoding: chunked", method="POST", body=b"0\r\n\r\n"), 400),
    ("a Connection field that is no list", get("/", "Connection: a b"), 400),
]:
    case(label)(lambda p, data=data, code=code: refused(p, data, code))


# Bodies of requests.

@case("content with a length")
def upload_fixed(p):
    client = p.client(get("/", "Content-Length: 5", method="POST", body=b"he"))
    origin = p.origin()
    _, *fields = origin.head()
    assert dict(names(fields))["content-length"] == "5" and "transfer-encoding" not in dict(names(fields)), fields
    assert origin.take(2) == b"he"  # It streams.
    client.send(b"llo")
    assert origin.take(3) == b"llo"
    origin.send(OK)
    assert status(client) == 200


@case("content in chunks")
def upload_chunked(p):
    client = p.client(get("/", "Transfer-Encoding: chunked", method="POST", body=b"2\r\nhe\r\n"))
    origin = p.origin()
    _, *fields = origin.head()
    assert dict(names(fields))["transfer-encoding"] == "chunked" and "content-length" not in dict(names(fields)), fields
    client.send(b"3\r\nllo\r\n0\r\nX-T: 1\r\n\r\n")
    assert origin.chunks() == b"hello"
    origin.send(OK)
    assert status(client) == 200


@case("content that stops early never looks whole")
def upload_cut(p):
    client = p.client(get("/", "Transfer-Encoding: chunked", method="POST", body=b"2\r\nhe\r\n"))
    origin = p.origin()
    origin.head()
    client.peer.shutdown(socket.SHUT_WR)
    data = origin.data
    while part := origin.peer.recv(4096):
        data += part
    assert data == b"2\r\nhe\r\n", data


@case("a large request and reply")
def large(p):
    content = bytes(range(256)) * 8192
    client = p.client()
    with ThreadPoolExecutor(1) as pool:
        writing = pool.submit(client.send, get("/", f"Content-Length: {len(content)}", method="POST", body=content))
        origin = p.origin()
        origin.head()
        assert origin.take(len(content)) == content
        writing.result()
        writing = pool.submit(origin.send, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n%b\r\n0\r\n\r\n" % (len(content), content))
        assert status(client) == 200 and client.chunks() == content
        writing.result()


@case("the origin allows the content")
def expect_ok(p):
    client = p.client(get("/", "Expect: 100-continue", "Content-Length: 2", method="POST"))
    origin = p.origin()
    _, *fields = origin.head()
    assert dict(names(fields)).get("expect", "").lower() == "100-continue", fields
    assert not client.ended(QUIET), "closed"  # No 100 before the origin's.
    origin.send(b"HTTP/1.1 100 Continue\r\n\r\n")
    assert status(client) == 100
    client.send(b"hi")
    assert origin.take(2) == b"hi"
    origin.send(OK)
    assert status(client) == 200


@case("the origin refuses the content")
def expect_no(p):
    client = p.client(get("/", "Expect: 100-continue", "Content-Length: 2", method="POST"))
    origin = p.origin()
    origin.head()
    origin.send(b"HTTP/1.1 417 No\r\nContent-Length: 2\r\n\r\nno")
    assert status(client) == 417 and client.take(2) == b"no"


@case("a refusal does not wait for the content")
def early(p):
    client = p.client(get("/", "Content-Length: 1000", method="POST", body=b"x" * 10))
    origin = p.origin()
    origin.head()
    assert origin.take(10) == b"x" * 10
    time.sleep(0.1)  # Let the proxy start to wait for the rest.
    begin = time.monotonic()
    origin.send(b"HTTP/1.1 413 Large\r\nContent-Length: 2\r\n\r\nno")
    assert status(client) == 413 and client.take(2) == b"no"
    assert time.monotonic() - begin < 2
    assert client.ended(), "kept a connection in the middle of a request"


def content(client, size):
    """The next bytes of a reply, whether it is in chunks or has a length."""
    if "transfer-encoding" not in dict(names(client.fields)):
        return client.take(size)
    body = b""
    while len(body) < size:
        while b"\r\n" not in client.data:
            client.more()
        length, client.data = client.data.split(b"\r\n", 1)
        assert length != b"0", f"ended after {body!r}"
        body += client.take(int(length, 16) + 2)[:-2]
    return body


def finish(client, origin):
    """The reply is whole, and both connections serve the next request."""
    if "transfer-encoding" in dict(names(client.fields)):
        assert client.take(5) == b"0\r\n\r\n"
    client.send(get("/next"))
    assert origin.head()[0] == "GET /next HTTP/1.1"
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


@case("a success passes while the request goes on")
def beside(p):
    client = p.client(get("/", "Transfer-Encoding: chunked", method="POST", body=b"3\r\none\r\n"))
    origin = p.origin()
    origin.head()
    assert origin.take(8) == b"3\r\none\r\n"
    time.sleep(0.1)  # Let the proxy start to wait for the rest.
    origin.send(b"HTTP/1.1 200 OK\r\nX-A: 1\r\nTransfer-Encoding: chunked\r\n\r\n")
    assert status(client) == 200 and ("x-a", "1") in names(client.fields)
    for word in (b"two", b"six", b"ten"):
        origin.send(b"3\r\n%b\r\n" % word)
        assert content(client, 3) == word
        client.send(b"3\r\n%b\r\n" % word)
        assert origin.take(8) == b"3\r\n%b\r\n" % word
    client.send(b"0\r\n\r\n")
    assert origin.take(5) == b"0\r\n\r\n"
    origin.send(b"0\r\n\r\n")
    finish(client, origin)


@case("a whole success comes before the request ends")
def ahead(p):
    client = p.client(get("/", "Content-Length: 300000", method="POST", body=b"x" * 10))
    origin = p.origin()
    origin.head()
    assert origin.take(10) == b"x" * 10
    time.sleep(0.1)
    origin.send(OK)
    assert status(client) == 200 and content(client, 2) == b"ok"
    client.send(b"y" * 299990)
    assert origin.take(299990) == b"y" * 299990
    finish(client, origin)


@case("a whole success comes before the request ends, and another request")
def ahead_other(p):
    client = p.client(get("/", "Content-Length: 6", method="POST", body=b"one"))
    origin = p.origin()
    origin.head()
    assert origin.take(3) == b"one"
    time.sleep(0.1)
    origin.send(OK)
    assert status(client) == 200 and content(client, 2) == b"ok"
    # The only connection is in the middle of the first request.
    assert status(p.client(get("/other"))) == 503
    client.send(b"two")
    assert origin.take(3) == b"two"
    finish(client, origin)


@case("a success without content while the request goes on")
def ahead_empty(p):
    client = p.client(get("/", "Content-Length: 6", method="POST", body=b"one"))
    origin = p.origin()
    origin.head()
    assert origin.take(3) == b"one"
    time.sleep(0.1)
    origin.send(b"HTTP/1.1 204 No Content\r\n\r\n")
    client.send(b"two")
    assert origin.take(3) == b"two" and status(client) == 204
    client.fields = []
    finish(client, origin)


@case("an early success to an HTTP/1.0 client")
def beside_old(p):
    client = p.client(get("/", "Content-Length: 6", method="POST", version="1.0", body=b"one"))
    origin = p.origin()
    origin.head()
    assert origin.take(3) == b"one"
    time.sleep(0.1)
    origin.send(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n")
    assert status(client, "transfer-encoding", "content-length") == 200 and client.take(5) == b"hello"
    client.send(b"two")
    assert origin.take(3) == b"two"
    origin.send(b"0\r\n\r\n")
    assert client.ended()


for side in ("origin", "client"):
    def beside_cut(p, side=side):
        client = p.client(get("/", "Transfer-Encoding: chunked", method="POST", body=b"3\r\none\r\n"))
        origin = p.origin()
        origin.head()
        assert origin.take(8) == b"3\r\none\r\n"
        time.sleep(0.1)
        origin.send(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\ntwo\r\n")
        assert status(client) == 200 and content(client, 3) == b"two"
        begin = time.monotonic()
        (origin if side == "origin" else client).peer.shutdown(socket.SHUT_WR)
        assert client.ended(), "looks whole"
        assert time.monotonic() - begin < 2, "only the time limit ended it"
        assert origin.ended()
        works(p)
    CASES.append((f"the {side} stops in the middle of both", beside_cut, {}))


@case("a success in place of 100 Continue")
def instead(p):
    client = p.client(get("/", "Expect: 100-continue", "Content-Length: 2", method="POST"))
    origin = p.origin()
    origin.head()
    origin.send(OK)
    assert status(client) == 200 and content(client, 2) == b"ok"


for code, reply in ((200, OK), (417, OK.replace(b"200 OK", b"417 No"))):
    for body in (b"", b"hi"):
        def unasked(p, code=code, reply=reply, body=body):
            """The origin did not ask for the content, so it may still wait for it.

            Our own request on this connection would then be read as that content."""
            client = p.client(get("/", "Expect: 100-continue", "Content-Length: 2", method="POST", body=body))
            origin = p.origin()
            origin.head()
            origin.send(reply)
            assert status(client) == code and content(client, 2) == b"ok"
            p.client(get("/next"))
            try:
                # Only the whole content makes this connection clean again, and only the client has it.
                seen = origin.take(2)
            except (AssertionError, ConnectionResetError):
                assert not origin.data, origin.data
                origin = p.origin()
            else:
                assert seen == body, f"{seen + origin.data!r} where the origin waits for content"
            assert origin.head()[0] == "GET /next HTTP/1.1"
        CASES.append((f"another request after an early {code} and no 100{', the content is here' if body else ''}", unasked, {"wait": 3000}))


for code, reply in ((200, OK), (417, OK.replace(b"200 OK", b"417 No"))):
    def unsaid(p, code=code, reply=reply):
        """The client has its answer and owes us the content. What comes next may be either."""
        client = p.client(get("/", "Expect: 100-continue", "Content-Length: 60", method="POST"))
        origin = p.origin()
        origin.head()
        origin.send(reply)
        assert status(client) == code and content(client, 2) == b"ok"
        try:
            client.send(get("/inner", "X-Long: " + "x" * 200))
        except (BrokenPipeError, ConnectionResetError):
            pass  # Closed already.
        assert client.ended(), "read content as a request"
        p.untouched()
        assert origin.ended(), "the origin connection stayed"
    CASES.append((f"the same client's next request after an early {code} and no 100", unsaid, {}))


for at_once in (True, False):
    def expect_empty(p, at_once=at_once):
        client = p.client(get("/", "Expect: 100-continue", "Transfer-Encoding: chunked", method="POST", body=b"0\r\n\r\n" if at_once else b""))
        origin = p.origin()
        origin.head()
        origin.send(b"HTTP/1.1 100 Continue\r\n\r\n")
        if not at_once:
            assert status(client) == 100
            client.send(b"0\r\n\r\n")
        assert origin.take(5) == b"0\r\n\r\n"
        origin.send(OK)
        seen = status(client)
        assert (status(client) if seen == 100 else seen) == 200 and content(client, 2) == b"ok"
        finish(client, origin)
    CASES.append((f"100 Continue for content that is empty{', already here' if at_once else ''}", expect_empty, {}))


@case("a refusal after a whole chunk")
def early_chunk(p):
    client = p.client(get("/", "Transfer-Encoding: chunked", method="POST", body=b"3\r\none\r\n"))
    origin = p.origin()
    origin.head()
    assert origin.take(8) == b"3\r\none\r\n"
    time.sleep(0.1)
    begin = time.monotonic()
    origin.send(b"HTTP/1.1 413 Large\r\nContent-Length: 2\r\n\r\nno")
    assert status(client) == 413 and client.take(2) == b"no"
    assert time.monotonic() - begin < 2
    assert client.ended(), "kept a connection in the middle of a request"


# What comes back.

def replied(p, reply, method="GET", version="1.1", end=False):
    client = p.client(get(method=method, version=version))
    origin = p.origin()
    origin.head()
    origin.send(reply)
    if end:
        origin.peer.shutdown(socket.SHUT_WR)
    return client, origin


@case("fields of a reply")
def reply_fields(p):
    client, _ = replied(p, b"HTTP/1.1 200 OK\r\nSet-Cookie: a=1\r\nConnection: X-Hop, close\r\nX-Hop: 1\r\nKeep-Alive: timeout=5\r\n"
                           b"Set-Cookie: b=2\r\nProxy-Authenticate: Basic\r\nUpgrade: h2c\r\nX-Stay: 1\r\nTrailer: X-T\r\nContent-Length: 2\r\n\r\nok")
    assert status(client) == 200
    fields = [f for f in names(client.fields) if f[0] != "date"]
    assert fields == [("set-cookie", "a=1"), ("set-cookie", "b=2"), ("x-stay", "1"), ("content-length", "2")], fields
    assert client.take(2) == b"ok"


@case("a reply arrives as it is made")
def prompt(p):
    client, origin = replied(p, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
    assert status(client) == 200
    for part in (b"one", b"two"):
        origin.send(b"3\r\n%b\r\n" % part)
        assert client.take(8) == b"3\r\n%b\r\n" % part
    origin.send(b"0\r\nX-T: 1\r\n\r\n")
    assert client.take(5) == b"0\r\n\r\n"


@case("a reply that ends with its connection")
def until_close(p):
    client, _ = replied(p, b"HTTP/1.1 200 OK\r\n\r\nhello", end=True)
    assert status(client, "content-length") == 200 and client.chunks() == b"hello"


@case("an HTTP/1.0 client gets no chunks")
def old_reply(p):
    client, _ = replied(p, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n", version="1.0")
    assert status(client, "transfer-encoding", "content-length") == 200
    assert client.take(5) == b"hello" and client.ended()


@case("a reply to HEAD")
def head(p):
    client, origin = replied(p, b"HTTP/1.1 200 OK\r\nContent-Length: 1234\r\n\r\n", method="HEAD")
    assert status(client) == 200 and dict(names(client.fields))["content-length"] == "1234"
    # Both connections are ready for the next request, each time.
    for _ in range(50):
        client.send(get(method="HEAD"))
        origin.head()
        origin.send(b"HTTP/1.1 200 OK\r\nContent-Length: 1234\r\n\r\n")
        assert status(client) == 200
    client.send(get("/next"))
    assert origin.head()[0] == "GET /next HTTP/1.1"
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


for code in (204, 304):
    def empty(p, code=code):
        client, origin = replied(p, b"HTTP/1.1 %d X\r\nETag: \"a\"\r\n\r\n" % code)
        assert status(client, "content-length", "transfer-encoding") == code and dict(names(client.fields))["etag"] == '"a"'
        client.send(get("/next"))
        assert origin.head()[0] == "GET /next HTTP/1.1"
        origin.send(OK)
        assert status(client) == 200 and client.take(2) == b"ok"
    case(f"a reply {code} without content")(empty)


@case("a reply of another status")
def other(p):
    client, _ = replied(p, b"HTTP/1.1 599 Odd\r\nContent-Length: 2\r\n\r\nok")
    assert status(client) == 599 and client.take(2) == b"ok"


for label, reply in [
    ("a length and chunks in a reply", b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"),
    ("two lengths in a reply", b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\nab"),
    ("an unknown coding in a reply", b"HTTP/1.1 200 OK\r\nTransfer-Encoding: x\r\n\r\nab"),
    ("a folded field in a reply", b"HTTP/1.1 200 OK\r\nX-A: 1\r\n 2\r\nContent-Length: 2\r\n\r\nok"),
    ("a space before a colon in a reply", b"HTTP/1.1 200 OK\r\nContent-Length : 2\r\n\r\nok"),
    ("a switch that nobody asked for", b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: x\r\n\r\n"),
    ("a value that we cannot write", b"HTTP/1.1 200 OK\r\nX-A: caf\xe9\r\nContent-Length: 2\r\n\r\nok"),
    ("a Connection field that is no list in a reply", b"HTTP/1.1 200 OK\r\nConnection: a b\r\nContent-Length: 2\r\n\r\nok"),
    ("a value that we cannot write in an interim reply", b"HTTP/1.1 103 Early Hints\r\nX-A: caf\xe9\r\n\r\n" + OK),
    ("no reply at all", b""),
]:
    def bad(p, reply=reply):
        client, origin = replied(p, reply, end=True)
        assert (seen := status(client)) == 502, seen
        body = client.take(int(dict(names(client.fields)).get("content-length", 0)))
        assert b"127.0.0.1" not in body and len(body) < 40, body
    case(label)(bad)


HINT = b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\nConnection: X-Hop\r\nX-Hop: 1\r\nDate: now\r\nLink: </b>\r\n\r\n"


@case("an interim reply passes before the final one")
def hint(p):
    client, origin = replied(p, HINT)
    first, *fields = client.head()
    assert first == "HTTP/1.1 103 Early Hints" and names(fields) == [("link", "</a>"), ("link", "</b>")], fields
    assert not client.ended(QUIET)
    origin.send(b"HTTP/1.1 199 Odd\r\n\r\n")
    code, *rest = client.head()
    assert code.split(" ")[:2] == ["HTTP/1.1", "199"] and not rest, (code, rest)
    origin.send(b"HTTP/1.1 200 OK\r\nX-A: 1\r\nContent-Length: 2\r\n\r\nok")
    assert status(client, "link") == 200 and client.take(2) == b"ok"
    client.send(get("/next"))
    assert origin.head()[0] == "GET /next HTTP/1.1"
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


@case("too many interim replies")
def flood(p):
    client, _ = replied(p, b"HTTP/1.1 102 Wait\r\n\r\n" * 40 + OK)
    seen = 0
    while (code := client.head()[0].split(" ")[1]) == "102":
        seen += 1
    assert code == "502" and seen == 16, (code, seen)


@case("an HTTP/1.0 client gets no interim reply")
def old_hint(p):
    client, origin = replied(p, HINT, version="1.0")
    assert not client.ended(QUIET)
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


@case("an interim reply passes during the upload")
def hint_early(p):
    client = p.client(get("/", "Content-Length: 4", method="POST", body=b"ab"))
    origin = p.origin()
    origin.head()
    assert origin.take(2) == b"ab"
    origin.send(HINT)
    assert client.head()[0] == "HTTP/1.1 103 Early Hints"
    client.send(b"cd")
    assert origin.take(2) == b"cd"
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


@case("an interim reply passes before and after the origin allows the content")
def hint_allowed(p):
    client = p.client(get("/", "Content-Length: 2", "Expect: 100-continue", method="POST"))
    origin = p.origin()
    origin.head()
    origin.send(HINT)
    assert client.head()[0] == "HTTP/1.1 103 Early Hints"
    assert not client.ended(QUIET)
    origin.send(b"HTTP/1.1 100 Continue\r\n\r\n")
    assert client.head() == ["HTTP/1.1 100 Continue"]
    assert not client.ended(QUIET)
    origin.send(HINT)
    assert client.head()[0] == "HTTP/1.1 103 Early Hints"
    client.send(b"ab")
    assert origin.take(2) == b"ab"
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


@case("nothing follows half an interim reply", exchange=2500)
def stuck(p):
    client = p.client()
    client.peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 16)
    origin, sizes = None, []

    def asked(wait):
        origin.peer.settimeout(wait)
        try:
            return bool(origin.head())
        except TimeoutError:
            return False
        finally:
            origin.peer.settimeout(TIMEOUT)

    def reply(size):
        origin.send(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % size + b"x" * size)
        sizes.append(size)
        client.send(get())

    # Fill what the system holds for a client that does not read.
    client.send(get())
    origin = p.origin()
    origin.head()
    reply(200000)
    while asked(QUIET):
        reply(200000)
    # The system waits for a good part to be read before it takes more. Then fill most of that.
    while not asked(0.02):
        goal = len(client.data) + 200000
        while len(client.data) < goal:
            client.more()
    if len(client.data) > 700000:
        reply(len(client.data) - 600000)
        origin.head()
    field = b"X-A: " + b"x" * 8000 + b"\r\n"
    try:
        for _ in range(16):
            origin.send(b"HTTP/1.1 103 Early Hints\r\n" + field * 7 + b"\r\n")
    except OSError:
        pass
    time.sleep(3)
    try:
        while True:
            client.more()
    except (AssertionError, ConnectionResetError):  # A close, or one that also drops what we did not read.
        pass
    for size in sizes:
        if len(client.data) < size + 200:
            return
        assert status(client) == 200 and client.take(size) == b"x" * size
    heads = client.data.split(b"HTTP/1.1 ")[1:]
    assert all(head.endswith(b"\r\n\r\n") for head in heads[:-1]), [head[:60] for head in heads]


@case("a reply cut short never looks whole")
def cut(p):
    client, _ = replied(p, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\none\r\n", end=True)
    assert status(client) == 200 and client.take(8) == b"3\r\none\r\n" and client.ended()


@case("a reply with a length cut short")
def cut_fixed(p):
    client, _ = replied(p, b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\none", end=True)
    assert status(client) == 200 and client.take(3) == b"one" and client.ended()


# Connections, with room for one in the pool.

def works(p):
    """The place is free again, on this connection or a new one."""
    client = p.client(get("/after"))
    origin = p.origin()
    assert origin.head()[0] == "GET /after HTTP/1.1"
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


# The requests of comparison/proxies/run.py turned into replies. Each holds a second
# reply where a reader with another view of the framing would find one. The rules
# are RFC 9112 §2.2, §5.1, §5.2, §6.1, §6.3 and §7.1.
EVIL = b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nevil"
# Less than a pool keeps an idle connection, so only the rule can end it.
AT_ONCE = 1.5
SIZE, CODED = b"Content-Length: %d\r\n", b"Transfer-Encoding: chunked\r\n"
CUT = SIZE % (5 + len(EVIL)) + b"\r\n0\r\n\r\n" + EVIL
HEAD = {
    "a length with a sign": b"Content-Length: +%d\r\n\r\n" % len(EVIL) + EVIL,
    "a list of two lengths": b"Content-Length: 0, %d\r\n\r\n" % len(EVIL) + EVIL,
    "a length with a space inside": b"Content-Length: 0 %d\r\n\r\n" % len(EVIL) + EVIL,
    "a length too large to count": b"Content-Length: 99999999999999999999999\r\n\r\n" + EVIL,
    "chunked spelled xchunked": b"Transfer-Encoding: xchunked\r\n" + CUT,
    "chunked and then identity": b"Transfer-Encoding: chunked, identity\r\n" + CUT,
    "chunked twice": CODED + CODED + b"\r\n0\r\n\r\n" + EVIL,
    "a vertical tab before chunked": b"Transfer-Encoding: \x0bchunked\r\n" + CUT,
    "a NUL after chunked": b"Transfer-Encoding: chunked\x00\r\n" + CUT,
    "a space before the colon of chunked": b"Transfer-Encoding : chunked\r\n" + CUT,
    "chunked on a folded line": b"Transfer-Encoding:\r\n chunked\r\n" + CUT,
    "a bare LF that hides chunked": b"X: y\nTransfer-Encoding: chunked\r\n" + CUT,
    "a bare CR that hides chunked": b"X: y\rTransfer-Encoding: chunked\r\n" + CUT,
}
CHUNKED = {
    "a chunk size of 65 bits": b"10000000000000000\r\n" + EVIL + b"\r\n0\r\n\r\n",
    "a chunk size with 0x": b"0x%x\r\n%s\r\n0\r\n\r\n" % (len(EVIL), EVIL),
    "a chunk size with a sign": b"-%x\r\n%s\r\n0\r\n\r\n" % (len(EVIL), EVIL),
    "a chunk size that ends in a bare LF": b"%x\n%s\r\n0\r\n\r\n" % (len(EVIL), EVIL),
    "a bare LF inside a chunk extension": b"2;\nxx\r\n%x\r\n0\r\n\r\n%s\r\n0\r\n\r\n" % (len(EVIL) + 5, EVIL),
    "a chunk without its CRLF": b"1\r\nx0\r\n\r\n" + EVIL,
    "more data than the chunk says": b"1\r\nxyz\r\n0\r\n\r\n" + EVIL,
}


def rest(client):
    """All that comes until the proxy closes."""
    try:
        while part := client.peer.recv(1 << 16):
            client.data += part
    except ConnectionResetError:
        pass
    return client.data


for label, bytes_ in [*HEAD.items(), *((name, CODED + b"\r\n" + data) for name, data in CHUNKED.items())]:
    def hidden(p, reply=b"HTTP/1.1 200 OK\r\n" + bytes_, chunked=label in CHUNKED):
        client, origin = replied(p, reply)
        code = status(client)
        if code == 502:
            assert b"evil" not in client.take(int(dict(names(client.fields)).get("content-length", 0)))
        else:
            # The head was good and went out. The end of the reply must not.
            assert chunked and code == 200, code
            data = rest(client)
            assert b"evil" not in data and not data.endswith(b"0\r\n\r\n"), data
        assert origin.ended(AT_ONCE)
        works(p)
    case(f"{label} in a reply")(hidden)


for label, method, first in [("a reply to HEAD", "HEAD", SIZE % 2), ("a reply 204", "GET", b""), ("a reply 304", "GET", b"ETag: \"a\"\r\n")]:
    def bare(p, method=method, code=int(label[8:]) if label[8:].isdigit() else 200, first=first):
        client, origin = replied(p, b"HTTP/1.1 %d X\r\n%s\r\n" % (code, first) + EVIL, method=method)
        assert status(client) == code
        assert origin.ended(AT_ONCE)
        works(p)
        assert not client.ended(QUIET)
    case(f"another reply right after {label}")(bare)


@case("trailers of a reply reach nobody")
def trailer(p):
    client, origin = replied(p, b"HTTP/1.1 200 OK\r\n" + CODED + b"\r\n2\r\nok\r\n0\r\nX-User: eve\r\n\r\n")
    assert status(client) == 200 and client.chunks() == b"ok" and not client.ended(QUIET)
    p.client(get("/after"))
    assert origin.head()[0] == "GET /after HTTP/1.1"


@case("a reply whose trailer has a length never looks whole")
def framing_trailer(p):
    """RFC 9110 §6.5.1 forbids it. Our clients refuse the reply."""
    client, origin = replied(p, b"HTTP/1.1 200 OK\r\n" + CODED + b"\r\n2\r\nok\r\n0\r\nContent-Length: %d\r\n\r\n" % len(EVIL) + EVIL)
    assert status(client) == 200
    data = rest(client)
    assert b"evil" not in data and not data.endswith(b"0\r\n\r\n"), data
    assert origin.ended(AT_ONCE)
    works(p)


@case("two clients share one connection")
def shared(p):
    _, origin = sent(p, get("/", "Cookie: a=1"), "Cookie: a=1")
    second = p.client(get("/two"))
    first, *fields = origin.head()
    assert first == "GET /two HTTP/1.1" and "cookie" not in dict(names(fields)), fields
    origin.send(OK)
    assert status(second) == 200


@case("bytes after a reply reach nobody")
def extra(p):
    client, origin = replied(p, OK + b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nevil")
    assert status(client) == 200 and client.take(2) == b"ok" and origin.ended()
    works(p)


@case("a client that leaves gives its connection up")
def gone(p):
    client, origin = replied(p, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\none\r\n")
    assert status(client) == 200
    client.peer.close()
    begin = time.monotonic()
    try:
        while time.monotonic() - begin < 2.5:
            origin.send(b"3\r\ntwo\r\n")
            time.sleep(0.02)
        raise AssertionError("still reading from the origin")
    except (BrokenPipeError, ConnectionResetError):
        pass
    works(p)


def go(client, how):
    if how == "stops sending":
        return client.peer.shutdown(socket.SHUT_WR)
    if how == "resets":
        client.peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    client.peer.close()


# The proxies look once a second. The limit for the exchange is ten.
SOON = 3
for how in ("closes", "resets", "stops sending"):
    @case(f"a client that {how} while the origin is silent", most=1, exchange=10000)
    def left(p, how=how):
        client = p.client(get())
        origin = p.origin()
        origin.head()
        go(client, how)
        assert origin.ended(SOON), "still waiting for the origin"
        if how == "stops sending":
            assert client.ended(SOON), "still open"
        works(p)

    @case(f"a client that {how} during a quiet reply", most=1, exchange=10000)
    def left_quiet(p, how=how):
        client, origin = replied(p, b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\none\r\n")
        assert status(client) == 200 and client.take(8) == b"3\r\none\r\n"
        go(client, how)
        assert origin.ended(SOON), "still waiting for the origin"
        if how == "stops sending":
            assert client.ended(SOON), "still open"
        works(p)

    @case(f"a client that {how} after its upload", most=1, exchange=10000)
    def left_upload(p, how=how):
        client = p.client(get("/", "Content-Length: 5", method="POST", body=b"hello"))
        origin = p.origin()
        origin.head()
        assert origin.take(5) == b"hello"
        go(client, how)
        assert origin.ended(SOON), "still waiting for the origin"
        works(p)


@case("a client that leaves while it waits for a place", most=1, exchange=10000, wait=10000)
def left_waiting(p):
    held = p.client(get("/held"))
    origin = p.origin()
    origin.head()
    gone = p.client(get("/gone"))
    time.sleep(QUIET)
    gone.peer.close()
    time.sleep(1.5)
    origin.send(OK)
    assert status(held) == 200 and held.take(2) == b"ok"
    # The next request that reaches the origin, on either connection, is not the one of the client that left.
    client = p.client(get("/after"))
    try:
        first = origin.head()[0]
    except (AssertionError, ConnectionResetError):
        origin = p.origin()
        first = origin.head()[0]
    assert first == "GET /after HTTP/1.1", first
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


@case("a client that stays may wait", exchange=10000)
def patient(p):
    client = p.client(get())
    origin = p.origin()
    origin.head()
    assert not origin.ended(2.5)
    origin.send(OK)
    assert status(client) == 200 and client.take(2) == b"ok"


@case("a client that aborts its upload as the reply begins")
def aborted(p):
    """CVE-2021-36221. The proxy goes on."""
    for _ in range(20):
        client = p.client(get("/", "Transfer-Encoding: chunked", method="POST", body=b"5\r\nhello\r\n"))
        origin = p.origin()
        origin.head()
        origin.send(b"HTTP/1.1 403 No\r\nContent-Length: 100000\r\n\r\n" + b"x" * 50000)
        go(client, "resets")
        origin.peer.close()
    works(p)


@case("a proxy that forwards to itself stops")
def itself(p):
    client = p.client(get())
    origin = p.origin()
    head = origin.head()
    again = p.client("\r\n".join(head).encode("latin-1") + b"\r\n\r\n")
    assert status(again) == 508
    origin.send(b"HTTP/1.1 508 Loop Detected\r\nContent-Length: 0\r\n\r\n")
    assert status(client) == 508


@case("a reply of more than 4 GiB", exchange=60000)
def more_than_an_int(p):
    size, block = (4 << 30) + 5, b"x" * (1 << 20)
    client = p.client(get())
    origin = p.origin()
    origin.head()

    def answer():
        origin.send(f"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\n\r\n".encode())
        for _ in range(size >> 20):
            origin.send(block)
        origin.send(block[:size & 0xfffff])

    with ThreadPoolExecutor(1) as pool:
        sending = pool.submit(answer)
        fields = dict(names(client.head()[1:]))
        assert fields["content-length"] == str(size), fields
        got, buffer = client.data.count(b"x"), bytearray(1 << 20)
        while got < size:
            count = client.peer.recv_into(buffer)
            assert count, f"closed after {got} bytes"
            got += buffer.count(b"x", 0, count)
        client.data = b""
        sending.result()
    assert got == size, got
    again = p.client(get("/after"))
    assert origin.head()[0] == "GET /after HTTP/1.1"  # The same connection.
    origin.send(OK)
    assert status(again) == 200 and again.take(2) == b"ok"


@case("a reply over the client's limit")
def over_the_limit(p):
    client = p.client(get())
    origin = p.origin()
    origin.head()
    origin.send(f"HTTP/1.1 200 OK\r\nContent-Length: {(5 << 30) + 1}\r\n\r\n".encode())
    assert status(client) == 502


MANY, PIECE, EACH = 4, 65536, 12 << 20  # Under the 16 MiB that a client accepts.


def own_memory(process):
    """What the process holds itself. The kernel's socket buffers are not in it."""
    with open(f"/proc/{process.pid}/status") as lines:
        return sum(int(line.split()[1]) * 1024 for line in lines if line.startswith("RssAnon"))


def pump(end, data):
    """Offer data to a proxy whose other side has stopped. Return when nothing moves."""
    end.peer.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 65536)
    end.peer.settimeout(QUIET)
    sent = 0
    try:
        while sent < len(data):
            sent += end.peer.send(data[sent:sent + PIECE])
    except TimeoutError:
        pass
    end.peer.settimeout(TIMEOUT)
    return sent


def held_per_exchange(p, upload):
    """Bytes that the process holds for each exchange whose receiver does not read."""
    def exchange():
        content = b"x" * EACH
        if upload:
            client = p.client(get("/", f"Content-Length: {EACH}", method="POST"))
            origin = p.origin()
            origin.head()
            return lambda: pump(client, content), lambda: origin.take(EACH) == content
        client = p.client(get())
        origin = p.origin()
        origin.head()
        origin.send(f"HTTP/1.1 200 OK\r\nContent-Length: {EACH}\r\n\r\n".encode())
        return lambda: pump(origin, content), lambda: status(client) == 200
    exchange()  # The first one pays for what every later one uses.
    ready = [exchange() for _ in range(MANY)]
    before = own_memory(p.process)
    with ThreadPoolExecutor(MANY) as pool:
        moved = list(pool.map(lambda pair: pair[0](), ready))
    assert all(0 < sent for sent in moved), moved
    return (own_memory(p.process) - before) / MANY


for upload in (False, True):
    @case(f"a slow {'origin' if upload else 'client'} holds back the other side", most=8, exchange=20000)
    def bounded_memory(p, upload=upload):
        held = held_per_exchange(p, upload)
        assert held < 1 << 20, f"{held / 1024:.0f} KiB for each exchange"


@case("a client that stops reading leaves nothing in the kernel", exchange=5000)
def unread(p):
    """An ordinary close would keep the rest of the reply for minutes (#436)."""
    client = p.client(get())
    # A small window fills soon. Look in the kernel well before the exchange
    # runs out of time, also on a loaded machine.
    client.peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
    origin = p.origin()
    origin.head()
    origin.send(f"HTTP/1.1 200 OK\r\nContent-Length: {EACH}\r\n\r\n".encode())
    assert 0 < pump(origin, b"x" * EACH) < EACH, "the client's side never filled"
    mine = client.peer.getsockname()[1]
    held = kernel(p.port, mine)
    assert held and held[1], f"nothing waited in the kernel: {held}"
    until = time.monotonic() + TIMEOUT
    while held := kernel(p.port, mine):
        assert time.monotonic() < until, f"the kernel still holds {held}"
        time.sleep(.02)
    assert client.peer.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == errno.ECONNRESET


@case("a full pool keeps one place and answers the rest at once", most=1, wait=0)
def bounded(p):
    held = p.client(get("/slow"))
    origin = p.origin()
    origin.head()
    begin = time.monotonic()
    for _ in range(20):
        assert status(p.client(get("/more"))) == 503
    assert time.monotonic() - begin < 2
    origin.send(OK)
    assert status(held) == 200 and held.take(2) == b"ok"


@case("an origin that never answers", exchange=500)
def silent(p):
    client = p.client(get())
    origin = p.origin()
    origin.head()
    assert status(client) == 504 and origin.ended()
    works(p)


@case("no place in the pool", exchange=5000, wait=200)
def full(p):
    first = p.client(get())
    origin = p.origin()
    origin.head()
    assert status(p.client(get())) == 503
    origin.send(OK)
    assert status(first) == 200


@case("no origin")
def nobody(p):
    p.listener.close()
    assert status(p.client(get())) == 502


@case("a request is sent once")
def once(p):
    for method in ("GET", "POST"):
        client = p.client(get(method=method))
        origin = p.origin()
        origin.head()
        origin.peer.close()
        assert status(client) == 502
        p.untouched()


def attempt(command, item):
    name, run, options = item
    proxy = Proxy(command, **options)
    try:
        run(proxy)
    except (AssertionError, OSError, ValueError, KeyError) as error:
        return f"{name}: {type(error).__name__} {error}"
    finally:
        proxy.close()


def failures(command, cases=CASES, workers=4):
    with ThreadPoolExecutor(workers) as pool:
        return [found for found in pool.map(lambda item: attempt(command, item), cases) if found]


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    failed = False
    # "rust" is a rustc build of the Rattle checks. It carries no native verdict.
    commands = dict(STREAMING, rust=[os.environ.get("RUST_CHECKS", "")])
    for name in sys.argv[1:] or ["csharp", "blood", "rattle"]:
        found = failures(commands[name])
        failed |= bool(found)
        print(name, *found, sep="\n  ") if found else print(name, len(CASES), "proxy cases passed", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
