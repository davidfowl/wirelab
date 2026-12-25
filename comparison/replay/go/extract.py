"""Rebuild cases.json from Go's net/http tests at the pinned commit.

Request bytes are taken from the Go string literals themselves. Tables are
parsed from the source. Hand-written fragments are checked against the cited
lines, so a typo here fails the build instead of changing a case.

    python comparison/replay/go/extract.py [path-to-go-tree]

The default tree is comparison/sources/go. This script reads files only.
"""
import base64
import codecs
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
PIN = next(line.split()[2] for line in (ROOT / "evidence/sources.lock").read_text().splitlines()
           if line.startswith("golang/go "))
TREE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "comparison/sources/go"
HTTP = TREE / "src/net/http"
STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
ECHO = "target changed to /echo so that our example handler reads the body"
HOST = "Host: foo added, because Go's parser test has none and our servers would reject for that alone"
PARSER = ("Go's test calls ReadRequest directly. Go's server uses the same parser and answers 400 "
          "when it fails, but this test does not assert a status.")

cases = []
skipped = []


class Source:
    def __init__(self, name):
        self.name = name
        self.lines = [""] + (HTTP / name).read_text(encoding="utf-8", errors="surrogateescape").split("\n")

    def find(self, text, lo=1, hi=None, nth=0):
        hits = [n for n in range(lo, (hi or len(self.lines) - 1) + 1) if text in self.lines[n]]
        if len(hits) <= nth:
            raise SystemExit(f"{self.name}: {text!r} not found in {lo}-{hi}")
        return hits[nth]

    def scope(self, declaration):
        """Line range of a top-level func or var."""
        start = self.find(declaration)
        if not self.lines[start].startswith(declaration):
            raise SystemExit(f"{self.name}: {declaration!r} is not a declaration")
        return start, next(n for n in range(start + 1, len(self.lines)) if self.lines[n] in ("}", ")"))

    def text(self, lo, hi):
        return "\n".join(self.lines[lo:hi + 1])

    def strings(self, lo, hi):
        return [m for n in range(lo, hi + 1) for m in STRING.findall(self.lines[n].split("\t// ")[0])]

    def link(self, lo, hi):
        anchor = f"#L{lo}" + (f"-L{hi}" if hi != lo else "")
        return f"https://github.com/golang/go/blob/{PIN}/src/net/http/{self.name}{anchor}"


def go(text):
    """Decode the inside of a Go interpreted string literal to bytes."""
    return codecs.escape_decode(text.encode("utf-8", "surrogateescape"))[0]


def lit(source, text, lo, hi):
    """A hand-written literal. It must appear, quoted, in the cited lines."""
    if f'"{text}"' not in source.text(lo, hi):
        raise SystemExit(f"{source.name}:{lo}-{hi}: literal {text!r} is not in the source")
    return go(text)


def req_bytes(raw):
    """Go's reqBytes helper in serve_test.go and readrequest_test.go."""
    return raw.strip().replace("\n", "\r\n").encode() + b"\r\n\r\n"


def backtick(source, lo, hi):
    """The first raw string literal that starts in the given lines."""
    text = source.text(lo, hi)
    start = text.index("`") + 1
    return text[start:text.index("`", start)]


def encode(data):
    try:
        text = data.decode("utf-8")
        if json.loads(json.dumps(text)).encode("utf-8") == data:
            return {"request": text}
    except UnicodeDecodeError:
        pass
    return {"requestBase64": base64.b64encode(data).decode()}


def add(name, source, lines, data, kind, expect, **extra):
    case = {"name": name, "source": source.link(*lines), "kind": kind}
    case.update(data if isinstance(data, dict) else encode(data))
    case.update({k: v for k, v in extra.items() if v not in (None, False)})
    case["go"] = expect
    cases.append(case)
    return case


def retarget(data, old, new=b"/echo"):
    line, rest = data.split(b"\r\n", 1)
    method, target, version = line.split(b" ")
    assert target == old, (line, old)
    return b" ".join((method, new, version)) + b"\r\n" + rest


def add_host(data):
    line, rest = data.split(b"\r\n", 1)
    return line + b"\r\nHost: foo\r\n" + rest


def skip(test, count, why):
    skipped.append({"test": test, "cases": count, "why": why})


serve = Source("serve_test.go")
h1 = Source("http1_server_test.go")
readreq = Source("readrequest_test.go")
reqtest = Source("request_test.go")
chunked = Source("internal/chunked_test.go")

# writeMessage joins its lines with CRLF and adds one more CRLF.
# joinCRLF only joins. Check both helpers still read that way.
assert 'strings.Join(lines, "\\r\\n") + "\\r\\n"' in h1.text(*h1.scope("func (tc *http1TestConn) writeMessage"))
assert 'return strings.Join(s, "\\r\\n")' in h1.text(*h1.scope("func joinCRLF"))
for file in (serve, readreq):
    assert ('strings.ReplaceAll(strings.TrimSpace(req), "\\n", "\\r\\n") + "\\r\\n\\r\\n"'
            in file.text(*file.scope("func reqBytes")))


def blocks(source, lo, hi, key='\t\tname: "'):
    """Table entries that start with a name line and end before the next one."""
    starts = [n for n in range(lo, hi + 1) if source.lines[n].startswith(key)]
    for start in starts:
        end = next(n for n in range(start, hi + 1)
                   if source.lines[n].startswith(("\t}, {", "\t}} {"))) - 1
        yield start, end


def message(source, lo, hi, opener, closer):
    first = next(n for n in range(lo, hi + 1) if source.lines[n].strip().startswith(opener))
    last = next(n for n in range(first, hi + 1) if source.lines[n].strip() == closer)
    return [go(s) for s in source.strings(first + 1, last - 1)]


def number(source, lo, hi, field, default=None):
    found = re.search(rf"^\t\t{field}:\s+(\S+?),", source.text(lo, hi), re.MULTILINE)
    return found.group(1) if found else default


# --- serve_test.go: TestServerRequestBodyLength --------------------------------
lo, hi = serve.scope("func TestServerRequestBodyLength")
assert "conn.conn.Write([]byte(test.message))" in serve.text(lo, hi)
rows = list(blocks(serve, lo, hi))
assert len(rows) == 22, len(rows)
for start, end in rows:
    [name] = STRING.findall(serve.lines[start])
    data = b"\r\n".join(message(serve, start, end, "message: joinCRLF(", "),"))
    error = int(number(serve, start, end, "wantErrorStatus", "0"))
    closes = number(serve, start, end, "wantClose", "false") == "true"
    close_write = number(serve, start, end, "closeWrite", "false") == "true"
    title = f"TestServerRequestBodyLength/{name}"
    if error:
        add(title, serve, (start, end), data, "framing",
            {"status": error, "closes": closes, "rejected": True,
             "note": f"Go's server answers {error} and closes the connection."})
        continue
    length = number(serve, start, end, "wantBodyLength")
    expect = {"status": 200, "statusFrom": "handler", "rejected": False,
              "note": f"The handler runs, reads a body of {length} bytes and answers 200."}
    if close_write:
        expect["note"] += (" The test half-closes after writing. It then sees the connection still open, "
                           "which a replay over TCP cannot time the same way, so closes is not recorded.")
    else:
        expect["closes"] = closes
        expect["note"] += " The connection " + ("closes." if closes else "stays open.")
    add(title, serve, (start, end), data, "framing", expect, closeWrite=close_write)
    adapted = dict(expect, status=200)
    del adapted["statusFrom"]
    add(f"{title} [adapted: /echo]", serve, (start, end), retarget(data, b"/"), "framing", adapted,
        closeWrite=close_write, adapted=ECHO)

# --- serve_test.go: TestServerConnectionReuse ----------------------------------
lo, hi = serve.scope("func TestServerConnectionReuse")
assert "conn.writeMessage(test.message...)" in serve.text(lo, hi)
seen = {}
for start, end in blocks(serve, lo, hi):
    [name] = STRING.findall(serve.lines[start])
    title = f"TestServerConnectionReuse/{name}"
    block_start = start
    while not serve.lines[block_start - 1].startswith(("\t}{{", "\t}, {")):
        block_start -= 1
    if "skip:" in serve.text(block_start, end):
        skip(title, 1, "Go skips this case itself (go.dev/issue/75933).")
        continue
    data = b"\r\n".join(message(serve, start, end, "message: []string{", "},")) + b"\r\n"
    if data in seen:
        skip(title, 1, f"Same bytes and same expectation as {seen[data]}. Only the Go handler differs.")
        continue
    seen[data] = title
    reused = number(serve, start, end, "wantReused") == "true"
    want100 = number(serve, start, end, "want100Continue", "false") == "true"
    size = int(number(serve, start, end, "continueBodySize", "0"))
    assert number(serve, start, end, "wantResponse") == "200"
    reads = "io.Copy(io.Discard, req.Body)" in serve.text(start, end)
    expect = {"status": 200, "statusFrom": "handler", "rejected": False, "closes": not reused,
              "interim": [100] if want100 else [],
              "note": ("The handler " + ("reads the body" if reads else "does not read the body")
                       + " and answers 200. Go " + ("sends" if want100 else "sends no") + " 100 Continue and "
                       + ("keeps the connection." if reused else "closes the connection."))}
    if data.endswith(b"\r\n\r\nx\r\n"):
        expect["note"] += " Go's writeMessage helper puts a CRLF after the one-byte body."
    kind = "expect" if b"Expect:" in data else "persistence"
    extra = {"continueBody": "x" * size} if size else {}
    add(title, serve, (start, end), data, kind, expect, **extra)
    if reads or b"\r\n\r\nx" in data:
        adapted = dict(expect, status=200)
        del adapted["statusFrom"]
        add(f"{title} [adapted: /echo]", serve, (start, end), retarget(data, b"/"), kind, adapted,
            adapted=ECHO, **extra)

# --- http1_server_test.go: TestHTTP1ServerInvalidTrailers ----------------------
lo, hi = h1.scope("func TestHTTP1ServerInvalidTrailers")
assert "conn.writeMessage(test.request)" in h1.text(lo, hi)
assert 'conn.wantResponse("HTTP/1.1 200 OK", nil)' in h1.text(lo, hi) and "conn.wantClosed()" in h1.text(lo, hi)
rows = list(blocks(h1, lo, hi))
assert len(rows) == 4
for start, end in rows:
    [name] = STRING.findall(h1.lines[start])
    data = b"\r\n".join(message(h1, start, end, "request: joinCRLF(", "),")) + b"\r\n"
    title = f"TestHTTP1ServerInvalidTrailers/{name}"
    served = {"served": 1} if b"GET /smuggled" in data else {}
    add(title, h1, (start, end), data, "framing",
        {"status": 200, "statusFrom": "handler", "bodyError": True, "closes": True, **served,
         "note": "The handler gets an error reading the body. Go still writes the handler's 200, "
                 "then closes. Bytes after the bad trailer section must not run as a request."})
    add(f"{title} [adapted: /echo]", h1, (start, end), retarget(data, b"/"), "framing",
        {"rejected": True, "closes": True, **served, "inferred": ["rejected"],
         "note": "Go's handler gets an error reading the body and Go closes. An echo handler cannot "
                 "answer 2xx with a body it could not read, so a rejection is the comparable outcome."},
        adapted=ECHO)

# --- serve_test.go: TestInvalidChunkedBodies -----------------------------------
lo, hi = serve.scope("func TestInvalidChunkedBodies")
head = b"".join(lit(serve, s, lo, hi) for s in (
    r"POST / HTTP/1.1\r\n", r"Host: localhost\r\n", r"Transfer-Encoding: chunked\r\n",
    r"Connection: close\r\n", r"\r\n"))
assert "conn.CloseWrite()" in serve.text(lo, hi)
rows = [n for n in range(lo, hi) if serve.lines[n].startswith("\t\tname: ")]
assert len(rows) == 2
for n in rows:
    [name] = STRING.findall(serve.lines[n])
    [body] = STRING.findall(serve.lines[n + 1])
    title = f"TestInvalidChunkedBodies/{name}"
    add(title, serve, (n, n + 1), head + go(body), "framing",
        {"bodyError": True,
         "note": "The handler must get an error reading the body. Go asserts nothing on the wire."},
        closeWrite=True)
    add(f"{title} [adapted: /echo]", serve, (n, n + 1), retarget(head + go(body), b"/"), "framing",
        {"rejected": True, "inferred": ["rejected"],
         "note": "Go's handler gets an error reading the body. An echo handler cannot answer 2xx with "
                 "a body it could not read, so a rejection is the comparable outcome."},
        closeWrite=True, adapted=ECHO)

# --- serve_test.go: smuggling after a bad chunked body --------------------------
for test, fragments in (
    ("TestRequestBodyReadErrorClosesConnection", (
        r"POST /public HTTP/1.1\r\n", r"Host: test\r\n", r"Transfer-Encoding: chunked\r\n", r"\r\n",
        r"hax\r\n", r"GET /secret HTTP/1.1\r\n", r"Host: test\r\n", r"\r\n")),
    ("TestInvalidTrailerClosesConnection", (
        r"POST /public HTTP/1.1\r\n", r"Host: test\r\n", r"Trailer: hack\r\n",
        r"Transfer-Encoding: chunked\r\n", r"\r\n", r"3\r\n", r"hax\r\n", r"0\r\n",
        r"I'm not a valid trailer\r\n", r"GET /secret HTTP/1.1\r\n", r"Host: test\r\n", r"\r\n")),
):
    lo, hi = serve.scope(f"func {test}")
    first = serve.find("conn.readBuf.WriteString(", lo, hi)
    last = serve.find('"\\r\\n")', first, hi)
    assert [go(s) for s in serve.strings(first, last)] == [go(s) for s in fragments]
    data = b"".join(lit(serve, s, first, last) for s in fragments)
    assert "if numReqs != 1 {" in serve.text(lo, hi)
    add(test, serve, (first, last), data, "framing",
        {"served": 1,
         "note": "Exactly one request reaches the handler. The request for /secret after the bad body "
                 "must not run. The test uses an in-memory connection that ends after these bytes."})
    add(f"{test} [adapted: /echo]", serve, (first, last), retarget(data, b"/public"), "framing",
        {"served": 1, "rejected": True, "inferred": ["rejected"],
         "note": "Exactly one request reaches Go's handler and its body read fails. An echo handler "
                 "cannot answer 2xx, and the request for /secret must not run."},
        adapted=ECHO)

# --- serve_test.go: TestServerValidatesHostHeader ------------------------------
lo, hi = serve.scope("func TestServerValidatesHostHeader")
assert 'io.WriteString(&conn.readBuf, methodTarget+tt.proto+"\\r\\n"+tt.host+"\\r\\n")' in serve.text(lo, hi)
assert 'methodTarget := "GET / "' in serve.text(lo, hi)
seen = set()
count = 0
for n in range(lo, hi):
    row = re.match(r'\t\t\{"((?:[^"\\]|\\.)*)", "((?:[^"\\]|\\.)*)", (\d+)\}', serve.lines[n])
    if not row:
        continue
    count += 1
    proto, host, want = row.group(1), row.group(2), int(row.group(3))
    label = f"TestServerValidatesHostHeader/{proto} {host!r}"
    if proto == "PRI * HTTP/2.0":
        skip(label, 1, "The HTTP/2 connection preface. Not an HTTP/1.1 case.")
        continue
    if (proto, host) in seen:
        skip(label, 1, "The table lists this row twice.")
        continue
    seen.add((proto, host))
    target = "" if not proto.startswith("HTTP/") else "GET / "
    data = go(target + proto) + b"\r\n" + go(host) + b"\r\n"
    kind = "host" if proto.split()[-1] in ("HTTP/1.1", "HTTP/1.0") else "request-line"
    expect = {"status": want, "rejected": want != 200}
    if proto.startswith("CONNECT"):
        expect["statusFrom"] = "handler"
        expect["note"] = "Go lets CONNECT through without a Host header. The 200 is the test handler's."
    elif want == 200:
        expect["note"] = "Go accepts this and the handler answers 200."
    else:
        expect["note"] = f"Go's server answers {want}."
    add(label, serve, (n, n), data, kind, expect)
assert count == 25, count

# --- serve_test.go: TestServerValidatesHeaders ---------------------------------
lo, hi = serve.scope("func TestServerValidatesHeaders")
assert ('io.WriteString(&conn.readBuf, "GET / HTTP/1.1\\r\\nHost: foo\\r\\n"+tt.header+"\\r\\n")'
        in serve.text(lo, hi))
prefix = b"GET / HTTP/1.1\r\nHost: foo\r\n"
count = 0
for n in range(lo, hi):
    row = re.match(r'\t\t\{"((?:[^"\\]|\\.)*)", (\d+)\}', serve.lines[n])
    big = re.match(r'\t\t\{"Foo: " \+ strings\.Repeat\("x", 1<<21\) \+ "\\r\\n", (\d+)\}', serve.lines[n])
    if big:
        count += 1
        add("TestServerValidatesHeaders/'Foo: ' + 2097152 x", serve, (n, n),
            {"requestParts": [{"text": (prefix + b"Foo: ").decode()}, {"repeat": "x", "count": 1 << 21},
                              {"text": "\r\n\r\n"}]},
            "limits", {"status": int(big.group(1)), "rejected": True,
                       "note": "A 2 MiB field value is over Go's 1 MiB default header limit. "
                               "Go answers 431."})
        continue
    if not row:
        continue
    count += 1
    header, want = row.group(1), int(row.group(2))
    kind = "framing" if "Content-Length" in header else "headers"
    add(f"TestServerValidatesHeaders/{header!r}", serve, (n, n), prefix + go(header) + b"\r\n", kind,
        {"status": want, "rejected": want != 200,
         "note": "Go accepts this and the handler answers 200." if want == 200
         else f"Go's server answers {want}."})
assert count == 18, count

# --- serve_test.go: TestServerValidatesMethod ----------------------------------
lo, hi = serve.scope("func TestServerValidatesMethod")
assert 'tt.method+" / HTTP/1.1\\r\\nHost: foo.example\\r\\n\\r\\n"' in serve.text(lo, hi)
for method, want in (("GET", 200), ("GE(T", 400)):
    n = serve.find(f'{{"{method}", {want}}},', lo, hi)
    add(f"TestServerValidatesMethod/{method}", serve, (n, n),
        method.encode() + b" / HTTP/1.1\r\nHost: foo.example\r\n\r\n", "request-line",
        {"status": want, "rejected": want != 200,
         "note": "A valid method. The handler answers 200." if want == 200
         else "The method has a character that is not a token character. Go answers 400."})

# --- serve_test.go: TestUnsupportedTransferEncodingsReturn501 ------------------
lo, hi = serve.scope("func testUnsupportedTransferEncodingsReturn501")
template = lit(serve, r"POST / HTTP/1.1\r\nConnection: close\r\n", lo, hi) + \
    lit(serve, r"Host: localhost\r\nTransfer-Encoding: %s\r\n\r\n", lo, hi)
for coding, source_text in (("fugazi", '"fugazi",'), ("foo-bar", '"foo-bar",'), ("unknown", '"unknown",'),
                            ('" chunked"', '`" chunked"`,')):
    n = serve.find(source_text, lo, hi)
    add(f"TestUnsupportedTransferEncodingsReturn501/{coding}", serve, (n, n),
        template.replace(b"%s", coding.encode()), "framing",
        {"status": 501, "rejected": True, "closes": True,
         "note": "Go answers 501 Not Implemented with Connection: close and closes."})

# --- serve_test.go: TestServerExpect -------------------------------------------
table = serve.scope("var serverExpectTests")
lo, hi = serve.scope("func testServerExpect")
template = b"".join(lit(serve, s, lo, hi) for s in (
    r"POST /?readbody=%v HTTP/1.1\r\n", r"Connection: close\r\n", r"%s\r\n", r"Expect: %s\r\nHost: foo\r\n\r\n"))
assert 'contentLen := fmt.Sprintf("Content-Length: %d", test.contentLength)' in serve.text(lo, hi)
assert 'contentLen = "Transfer-Encoding: chunked"' in serve.text(lo, hi)
assert ('writeBody := test.contentLength != 0 && strings.ToLower(test.expectation) != "100-continue"'
        in serve.text(lo, hi))
assert 'body := strings.Repeat("A", test.contentLength)' in serve.text(lo, hi)
rows = [n for n in range(*table) if serve.lines[n].startswith("\texpectTest(")]
assert len(rows) == 8
expect_rows = []
for n in rows:
    length, expectation, read, want = re.match(
        r'\texpectTest\((\d+), "([^"]*)", (true|false), "([^"]*)"\),', serve.lines[n]).groups()
    expect_rows.append((n, n, int(length), False, expectation, read == "true", want))
n = serve.find('expectation:      "100-continue",', *table)
assert serve.lines[n + 1].strip() == "readBody:         true," and serve.lines[n + 2].strip() == "chunked:          true,"
assert serve.lines[n + 3].strip() == 'expectedResponse: "100 Continue",'
expect_rows.append((n - 1, n + 4, 0, True, "100-continue", True, "100 Continue"))
for first, last, length, is_chunked, expectation, read, want in expect_rows:
    framing = b"Transfer-Encoding: chunked" if is_chunked else b"Content-Length: %d" % length
    data = template.replace(b"%v", b"true" if read else b"false", 1).replace(b"%s", framing, 1) \
        .replace(b"%s", expectation.encode(), 1)
    body_sent = length != 0 and expectation.lower() != "100-continue"
    if body_sent:
        data += b"A" * length
    code = int(want.split()[0])
    label = (f"TestServerExpect/{'chunked' if is_chunked else f'Content-Length {length}'}, "
             f"Expect {expectation!r}, readbody={str(read).lower()}")
    if code == 100:
        expect = {"interim": [100],
                  "note": "The first line of the reply is 100 Continue. The test sends no body after it "
                          "and checks nothing else."}
    elif code == 417:
        expect = {"status": 417, "rejected": True, "interim": [],
                  "note": "An unknown expectation. Go's server answers 417 Expectation Failed."}
    else:
        expect = {"status": code, "statusFrom": "handler", "rejected": False, "interim": [],
                  "note": f"The first line of the reply is the handler's {code}, with no 100 Continue before it. "
                          + ("The handler reads the body." if read else "The handler does not read the body.")
                          + ("" if body_sent or length == 0 else " The test never sends the body.")}
    add(label, serve, (first, last), data, "expect", expect)
    if read:
        adapted = dict(expect)
        if adapted.pop("statusFrom", None):
            adapted["status"] = 200
        add(f"{label} [adapted: /echo]", serve, (first, last), retarget(data, b"/?readbody=true"), "expect",
            adapted, adapted=ECHO)

# --- serve_test.go: single requests --------------------------------------------
lo, hi = serve.scope("func TestConsumingBodyOnNextConn")
one = b"".join(lit(serve, s, lo, hi) for s in (
    r"POST / HTTP/1.1\r\n", r"Host: test\r\n", r"Content-Length: 11\r\n", r"\r\n", r"foo=1&bar=1"))
assert "for i := 0; i < 2; i++ {" in serve.text(lo, hi)
first, last = serve.find("for i := 0; i < 2; i++ {", lo, hi), serve.find('"foo=1&bar=1"))', lo, hi) + 1
expect = {"served": 2, "note": "The same POST is written twice. The handler sees two POST requests, "
                               "so the first body was consumed before the second request was read."}
add("TestConsumingBodyOnNextConn", serve, (first, last), one * 2, "persistence", expect)
add("TestConsumingBodyOnNextConn [adapted: /echo]", serve, (first, last), retarget(one, b"/") * 2,
    "persistence", dict(expect, status=200), adapted=ECHO + ". Both copies are changed.")

for test, text, note in (
    ("TestServeHTTP10Close", r"GET / HTTP/1.0\r\n\r\n",
     "An HTTP/1.0 request without keep-alive. The reply is marked close and the connection ends."),
    ("TestClientCanClose", r"GET / HTTP/1.1\r\nHost: foo\r\nConnection: close\r\n\r\n",
     "The client asks to close. The reply is marked close and the connection ends."),
):
    lo, hi = serve.scope(f"func {test}")
    assert "testTCPConnectionCloses(t," in serve.text(lo, hi)
    add(test, serve, (lo, hi), lit(serve, text, lo, hi), "persistence", {"closes": True, "served": 1, "note": note})
for test, why in (
    ("TestHandlersCanSetConnectionClose11", "The handler sets Connection: close. Our example handlers do not."),
    ("TestHandlersCanSetConnectionClose10", "The handler sets Connection: close. Our example handlers do not."),
    ("TestHTTP2UpgradeClosesConnection", "The HTTP/2 connection preface."),
    ("TestHTTP10KeepAlive204Response", "Needs a handler that answers 204."),
    ("TestHTTP11KeepAlive204Response", "Needs a handler that answers 204."),
    ("TestHTTP10KeepAlive304Response", "Needs a handler that answers 304."),
):
    serve.scope(f"func {test}")
    skip(test, 1, why)

lo, hi = serve.scope("func TestServerGracefulClose")
first = serve.find("conn.writeMessage(joinCRLF(", lo, hi)
last = serve.find("conn.wantClosed()", lo, hi)
data = b"\r\n".join(lit(serve, s, first, last) for s in (
    "POST / HTTP/1.1", "Host: foo.com", "Content-Length: 1000000", "")) + b"\r\n"
assert [go(s) for s in serve.strings(first, first + 5)] == data[:-2].split(b"\r\n")
add("TestServerGracefulClose", serve, (first, last), data, "persistence",
    {"status": 401, "statusFrom": "handler", "closes": True,
     "note": "The handler answers 401 without reading a 1000000 byte body that is never sent. "
             "Go writes the reply and then closes."})

lo, hi = serve.scope("func testOptions")
n = serve.find(r'conn.Write([]byte("OPTIONS * HTTP/1.1\r\nHost: foo.com\r\n\r\n"))', lo, hi)
add("TestOptions/OPTIONS *", serve, (n, n + 11), lit(serve, r"OPTIONS * HTTP/1.1\r\nHost: foo.com\r\n\r\n", n, n),
    "request-line", {"status": 200, "rejected": False,
                     "note": "Go's server answers OPTIONS * with 200 itself."})
n = serve.find(r'conn.Write([]byte("GET * HTTP/1.1\r\nHost: foo.com\r\n\r\n"))', lo, hi)
add("TestOptions/GET *", serve, (n, n + 10), lit(serve, r"GET * HTTP/1.1\r\nHost: foo.com\r\n\r\n", n, n),
    "request-line", {"status": 400, "rejected": True,
                     "note": "Go's ServeMux answers 400 to an asterisk target with a method other than "
                             "OPTIONS. Go's test sends this second on the same connection."})
serve.scope("func testOptionsHandler")
skip("TestOptionsHandler", 1, "Checks what the handler sees. Nothing is asserted on the wire.")

lo, hi = serve.scope("func testHTTP10ConnectionHeader")
for text, want in ((r"GET / HTTP/1.0\r\n\r\n", []), (r"OPTIONS * HTTP/1.0\r\n\r\n", []),
                   (r"GET / HTTP/1.0\r\nConnection: keep-alive\r\n\r\n", ["keep-alive"])):
    n = serve.find(f'req:    "{text}",', lo, hi)
    add(f"TestHTTP10ConnectionHeader/{go(text).decode()!r}", serve, (n, n + 1), lit(serve, text, n, n),
        "persistence", {"connection": want,
                        "note": "The reply has " + ("Connection: keep-alive." if want else "no Connection field.")})

lo, hi = serve.scope("func TestServerSetKeepAlivesEnabledClosesConns")
for label, lines_, start_line, want in (
    ("HTTP/1.1", ("GET / HTTP/1.1", "Host: example.tld", ""), "HTTP/1.1 200 OK", "HTTP/1.1"),
    ("HTTP/1.0 keep-alive", ("GET / HTTP/1.0", "Connection: keep-alive", ""), "HTTP/1.0 200 OK", "HTTP/1.0"),
):
    n = serve.find(f'"{lines_[0]}",', lo, hi)
    assert f'wantResponse("{start_line}", nil)' in serve.lines[n + 4]
    assert serve.lines[n - 1].strip().endswith("writeMessage(joinCRLF(")
    data = b"\r\n".join(lit(serve, s, n, n + 2) for s in lines_) + b"\r\n"
    add(f"TestServerSetKeepAlivesEnabledClosesConns/{label}", serve, (n - 1, n + 4), data, "persistence",
        {"status": 200, "version": want, "closes": False, "rejected": False,
         "note": f"The start line of the reply is {start_line} and the connection stays open and idle. "
                 "The rest of the test turns keep-alives off through the server API."})

lo, hi = serve.scope("func TestTolerateCRLFBeforeRequestLine")
data = b"".join(lit(serve, s, lo, hi) for s in (
    r"POST / HTTP/1.1\r\nHost: golang.org\r\nContent-Length: 3\r\n\r\nABC", r"\r\n\r\n",
    r"GET / HTTP/1.1\r\nHost: golang.org\r\n\r\n"))
expect = {"served": 2, "note": "Two requests reach the handler. Go ignores the two CRLFs between them."}
add("TestTolerateCRLFBeforeRequestLine", serve, (lo + 1, lo + 3), data, "request-line", expect)
add("TestTolerateCRLFBeforeRequestLine [adapted: /echo]", serve, (lo + 1, lo + 3), retarget(data, b"/"),
    "request-line", dict(expect, status=200), adapted=ECHO)

lo, hi = serve.scope("func TestIssue11549_Expect100")
raw = backtick(serve, lo, hi)
assert "if numReq != 2 {" in serve.text(lo, hi) and r'"Connection: close\r\n"' in serve.text(lo, hi)
add("TestIssue11549_Expect100", serve, (lo + 1, serve.find("`)", lo, hi)), req_bytes(raw), "expect",
    {"served": 2, "closes": True, "inferred": ["closes"],
     "note": "Two requests reach the handler. The second has Expect: 100-continue and a body the handler "
             "does not read, so Go marks its reply Connection: close and never serves /should-be-ignored. "
             "The test checks for the Connection: close field, not for the close itself."})
serve.scope("func TestIssue13893_Expect100")
skip("TestIssue13893_Expect100", 1, "Checks that the handler sees the Expect field. Nothing on the wire.")

# --- readrequest_test.go: reqTests ---------------------------------------------
lo, hi = readreq.scope("var reqTests")
entries = [n for n in range(lo, hi) if readreq.lines[n] == "\t{"]
ends = [n for n in range(lo, hi) if readreq.lines[n] == "\t},"]
assert len(entries) == len(ends) == 16
REQ = {
    0: ("request-line", "absolute-form target, body of 7 bytes, then 3 stray bytes"),
    1: ("other", "plain GET"),
    2: ("request-line", "path that starts with two slashes"),
    3: ("request-line", "target that is not an absolute path"),
    4: ("request-line", "missing target"),
    5: ("framing", "chunked body with a trailer field"),
    6: ("framing", "chunked body and Content-Length 9999"),
    7: ("framing", "chunked body and a Content-Length that is not a number"),
    8: ("request-line", "CONNECT with a domain name, no Host"),
    9: ("request-line", "CONNECT with an IP address, no Host"),
    10: ("request-line", "CONNECT with a path, no Host"),
    11: ("request-line", "NOTIFY *, no Host"),
    12: ("request-line", "OPTIONS *, no Host"),
    13: ("persistence", "Connection: close"),
    14: ("framing", "HEAD with Content-Length 0"),
}
for index, (start, end) in enumerate(zip(entries, ends)):
    last = start + 1
    while readreq.lines[last + 1].strip().startswith('"'):
        last += 1
    data = b"".join(go(s) for s in readreq.strings(start + 1, last))
    if index == 15:
        assert data.startswith(b"PRI * HTTP/2.0")
        skip("TestReadRequest/15 http2 client preface", 1, "The HTTP/2 connection preface.")
        continue
    kind, what = REQ[index]
    rejected = readreq.lines[last + 1] == "\t\tnil,"
    title = f"TestReadRequest/{index} {what}"
    has_host = b"\r\nHost:" in data
    expect = {"level": "parser"}
    if rejected:
        expect.update(rejected=True, note="ReadRequest returns an error. " + PARSER)
    elif has_host:
        expect.update(rejected=False, note="ReadRequest returns a request. " + PARSER)
        if "Close:            true," in readreq.text(start, end) or "Close:      true," in readreq.text(start, end):
            expect["note"] = "ReadRequest returns a request with Close set. " + PARSER
            if kind == "persistence" or index == 14:
                expect.update(closes=True, inferred=["closes"])
    else:
        expect["note"] = ("ReadRequest returns a request, but Go's server would then reject an HTTP/1.1 "
                          "request with no Host unless it is CONNECT. Nothing here is comparable. " + PARSER)
    add(title, readreq, (start, end), data, kind, expect)
    if index in (5, 6):
        adapted = {"level": "parser", "status": 200, "rejected": False, "inferred": ["status"],
                   "note": "ReadRequest returns a request with body 'foobar'. An echo handler can answer "
                           "200 with it. " + PARSER}
        if index == 6:
            adapted.update(closes=True, inferred=["status", "closes"])
            adapted["note"] = adapted["note"].replace("body 'foobar'", "body 'foobar' and Close set")
        add(f"{title} [adapted: /echo]", readreq, (start, end), retarget(data, b"/"), kind, adapted, adapted=ECHO)

# --- readrequest_test.go: badRequestTests --------------------------------------
lo, hi = readreq.scope("var badRequestTests")


def bad(name, kind, first, last, data, note, host=False):
    title = f"TestReadRequest_Bad/{name}"
    add(title, readreq, (first, last), data, kind,
        {"level": "parser", "rejected": True, "note": note + " " + PARSER})
    if host:
        add(f"{title} [adapted: Host]", readreq, (first, last), add_host(data), kind,
            {"level": "parser", "rejected": True, "inferred": ["rejected"],
             "note": note + " With a Host field added the two lengths are still the only fault. " + PARSER},
            adapted=HOST)


n = readreq.find('{"bad_connect_host", reqBytes("', lo, hi)
[_, text] = STRING.findall(readreq.lines[n])
bad("bad_connect_host", "request-line", n, n, req_bytes(go(text).decode()),
    "ReadRequest returns an error for this CONNECT target.")
n = readreq.find('{"smuggle_two_contentlen", reqBytes(`', lo, hi)
bad("smuggle_two_contentlen", "framing", n, n + 4, req_bytes(backtick(readreq, n, n + 4)),
    "Two Content-Length fields with different values. ReadRequest returns an error.", host=True)
n = readreq.find('{"smuggle_two_content_len_head", reqBytes(`', lo, hi)
bad("smuggle_two_content_len_head", "framing", n, n + 5, req_bytes(backtick(readreq, n, n + 5)),
    "Two Content-Length fields with different values on a HEAD. ReadRequest returns an error.")
n = readreq.find('{"leading_space_in_header", reqBytes(`', lo, hi)
bad("leading_space_in_header", "headers", n, n + 1, req_bytes(backtick(readreq, n, n + 1)),
    "The first field line starts with a space. ReadRequest returns an error.")
n = readreq.find('{"leading_tab_in_header", reqBytes(`', lo, hi)
assert readreq.lines[n + 1] == '` + "\\t" + `Host: foo`)},'
bad("leading_tab_in_header", "headers", n, n + 1, req_bytes("GET / HTTP/1.1\n" + "\t" + "Host: foo"),
    "The first field line starts with a tab. ReadRequest returns an error.")

# --- request_test.go: readRequestErrorTests ------------------------------------
lo, hi = reqtest.scope("var readRequestErrorTests")
starts = [n for n in range(lo, hi) if re.match(r"\t\d+: +\{", reqtest.lines[n])]
assert len(starts) == 11
ERRORS = {
    0: (False, "headers", "field with no space after the colon, no Host", False),
    1: (True, "headers", "input ends inside the header section", False),
    3: (False, "host", "HEAD with no fields at all", False),
    4: (True, "framing", "Content-Length 10 and 0", True),
    5: (True, "framing", "Content-Length 10 and 6", True),
    6: (False, "framing", "Content-Length '6 ', '6' and '6'", True),
    7: (True, "framing", "Content-Length 1 and '6 '", True),
    8: (True, "framing", "empty Content-Length and Content-Length 3", True),
    9: (False, "framing", "HEAD with Content-Length 0 twice", True),
    10: (True, "host", "two Host fields", False),
}
for index, start in enumerate(starts):
    end = starts[index + 1] - 1 if index + 1 < len(starts) else hi - 1
    while reqtest.lines[end].strip() == "" or reqtest.lines[end].strip().startswith("//"):
        end -= 1
    strings = reqtest.strings(start, end)
    if index == 2:
        assert strings[0] == ""
        skip("TestReadRequestErrors/2", 1, "Empty input. There is no request to send.")
        continue
    rejected, kind, what, with_host = ERRORS[index]
    text = reqtest.text(start, end)
    stated = ("err:" in text and 'err:    ""' not in text) or "Error()" in text
    assert stated == rejected, (index, text)
    data = go(strings[0])
    title = f"TestReadRequestErrors/{index} {what}"
    expect = {"level": "parser"}
    truncated = index == 1
    if rejected:
        expect.update(rejected=True, note="ReadRequest returns an error. " + PARSER)
        if b"\r\nHost:" not in data and not truncated:
            expect["note"] += " The input has no Host field, so a rejection by our servers may be for that."
    elif b"\r\nHost:" in data:
        expect.update(rejected=False, note="ReadRequest returns a request. " + PARSER)
    else:
        expect["note"] = ("ReadRequest returns a request, but Go's server would then reject an HTTP/1.1 "
                          "request with no Host. Nothing here is comparable. " + PARSER)
    add(title, reqtest, (start, end), data, kind, expect, closeWrite=truncated)
    if with_host:
        adapted = {"level": "parser", "rejected": rejected, "inferred": ["rejected"],
                   "note": ("ReadRequest returns an error" if rejected else "ReadRequest returns a request")
                   + " for the original bytes. The Host field does not change that. " + PARSER}
        add(f"{title} [adapted: Host]", reqtest, (start, end), add_host(data), kind, adapted, adapted=HOST)

# --- internal/chunked_test.go: bodies wrapped in a request ---------------------
WRAP = b"POST /echo HTTP/1.1\r\nHost: foo\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
WRAPPED = ("Go's test feeds these body bytes to its chunked reader with no request around them. "
           "This request head was added: " + json.dumps(WRAP.decode())[1:-1])
READER = "Go's test calls the chunked reader directly, so no status is asserted."

lo, hi = chunked.scope("func TestChunkInvalidInputs")
rows = [n for n in range(lo, hi) if chunked.lines[n].startswith("\t\tname: ")]
assert len(rows) == 4
for n in rows:
    [name] = STRING.findall(chunked.lines[n])
    [body] = STRING.findall(chunked.lines[n + 1])
    add(f"TestChunkInvalidInputs/{name} [adapted: wrapped]", chunked, (n, n + 1), WRAP + go(body) + b"\r\n",
        "framing", {"level": "parser", "rejected": True, "inferred": ["rejected"],
                    "note": "The chunked reader returns an error. " + READER},
        adapted=WRAPPED + ". A final CRLF was added after Go's bytes.")

lo, hi = chunked.scope("func TestChunkReadingIgnoresExtensions")
first, last = lo + 1, lo + 5
body = b"".join(go(s) for s in chunked.strings(first, last))
assert body.endswith(b"0;someextension=sometoken\r\n") and body.startswith(b'7;ext="some quoted string"\r\n')
add("TestChunkReadingIgnoresExtensions [adapted: wrapped]", chunked, (first, last), WRAP + body + b"\r\n",
    "framing", {"level": "parser", "status": 200, "rejected": False, "inferred": ["status", "rejected"],
                "note": "The chunked reader ignores three chunk extensions and returns "
                        "'hello, world! 0123456789abcdef'. " + READER},
    adapted=WRAPPED + ". A final CRLF was added to end the empty trailer section.")

lo, hi = chunked.scope("func TestParseHexUint")
for size, error, note in (
    ("x", True, "'x' is not a hex digit."),
    ("0000000000000000", False, "Sixteen zeros is the last chunk."),
    ("0000000000000001", False, "Fifteen zeros and a one is a chunk of one byte."),
    ("000000000000bogus", True, "'bogus' has characters that are not hex digits."),
    ("00000000000000000", True, "Seventeen digits is too long for Go, though the value is zero. "
                                "Go's comment says it could accept this."),
    ("10000000000000000", True, "The value is 2^64. Too large."),
    ("00000000000000001", True, "Seventeen digits is too long for Go, though the value is one. "
                                "Go's comment says it could accept this."),
    ("", True, "An empty chunk size."),
):
    n = chunked.find(f'{{"{size}", ', lo, hi)
    zero = size and not error and int(size, 16) == 0
    body = size.encode() + (b"\r\n\r\n" if zero else b"\r\nX\r\n0\r\n\r\n")
    expect = {"level": "parser", "rejected": error, "inferred": ["rejected"],
              "note": ("parseHexUint returns an error. " if error else "parseHexUint returns the value. ")
              + note + " Go's test calls parseHexUint with the size alone."}
    if not error:
        expect.update(status=200, inferred=["status", "rejected"])
    add(f"TestParseHexUint/{size!r} [adapted: wrapped]", chunked, (n, n), WRAP + body, "framing", expect,
        adapted=WRAPPED + ". Go's test has only the chunk size. The rest of the body was added: "
        + ("the size line ends the body." if zero else "one byte of data 'X' and a last chunk."))
skip("TestParseHexUint/ffffffffffffffff and 0 to 1234", 1236,
     "A chunk of 2^64-1 bytes cannot be sent, and the 1235 small sizes add nothing on the wire.")

lo, hi = chunked.scope("func TestIncompleteChunk")
n = chunked.find("const valid = ", lo, hi)
valid = b"".join(go(s) for s in chunked.strings(n, n))
assert valid == b"4\r\nabcd\r\n5\r\nabc\r\n\r\n0\r\n"
assert "for i := 0; i < len(valid); i++ {" in chunked.text(lo, hi)
for i in range(len(valid)):
    add(f"TestIncompleteChunk/first {i} bytes [adapted: wrapped]", chunked, (n, n + 8), WRAP + valid[:i],
        "framing", {"level": "parser", "rejected": True, "inferred": ["rejected"],
                    "note": f"The body ends after {i} of {len(valid)} bytes. The chunked reader returns "
                            "an unexpected EOF error. " + READER},
        adapted=WRAPPED + ". The runner half-closes after the last byte.", closeWrite=True)
add("TestIncompleteChunk/complete [adapted: wrapped]", chunked, (n, n + 13), WRAP + valid + b"\r\n",
    "framing", {"level": "parser", "status": 200, "rejected": False, "inferred": ["status", "rejected"],
                "note": "The chunked reader returns 'abcd' and 'abc\\r\\n' with no error. " + READER},
    adapted=WRAPPED + ". A final CRLF was added to end the empty trailer section.")

# --- candidates not taken -------------------------------------------------------
for test, count, why in (
    ("TestHandlerBodyClose", 8, "Asserts how far Go reads ahead when a handler closes the body. Bodies up to 1 MiB."),
    ("TestServerUnreadRequestBodyLittle", 1, "Asserts Go's internal read buffer length."),
    ("TestServerUnreadRequestBodyLarge", 1, "A 1 MiB body. TestServerConnectionReuse/large body covers the close."),
    ("TestHandlerFinishSkipBigContentLengthRead", 1, "Asserts Go's internal read buffer length."),
    ("TestRequestBodyTimeoutClosesConnection", 1, "Needs a 600 ms pause inside the body and a server read timeout."),
    ("TestRequestLimit", 1, "The request is built by Go's client, so the bytes are not in the test. "
                            "TestServerValidatesHeaders has a 431 case."),
    ("TestContentLengthZero", 2, "Needs a handler that writes nothing."),
    ("TestHTTP1ServerIdentityResponse", 1, "Needs a handler that writes a short body."),
    ("TestHTTP1ServerSwitchingProtocolsWithoutHijack", 2, "Needs a handler that answers 101."),
    ("TestServerCONNECTSuccess and TestServerCONNECTFailure", 2, "Need a handler that answers CONNECT."),
    ("TestServerHandlersCanHandleH2PRI", 1, "The HTTP/2 connection preface."),
    ("TestServerTimeouts, TestServerIdleTimeout, TestServerCancelsReadHeaderTimeoutWhenIdle and similar", 6,
     "Timing and server settings."),
    ("TestTLSServerRejectHTTPRequests", 1, "TLS."),
    ("Hijack, CloseNotifier, ConnState and background read tests", 9, "Go handler and server API behaviour."),
    ("TestServerBufferedChunking, TestHeaderToWire, early hints and other rawResponse tests", 10,
     "Assert what a Go handler's calls put in the reply."),
    ("TestServerIdleKeepAlive and TestServerAbortsWriteOnConnReadError", 3, "Timing and handler context."),
    ("TestStarRequest", 1, "The test returns early if the request does not parse, so it asserts nothing."),
    ("TestParseHTTPVersion", 17, "Version strings alone, not requests. TestServerValidatesHostHeader has version cases."),
    ("TestParseContentLength", 6, "Values alone. TestServerRequestBodyLength sends the same values in requests."),
    ("TestChunkReaderTooMuchOverhead", 1, "About 100 MB of chunk extensions."),
    ("TestChunkReaderByteAtATime", 1, "A million one-byte chunks."),
    ("TestChunk, TestChunkReadMultiple, TestChunkReadPartial, TestChunkEndReadError, TestChunkReaderAllocs", 5,
     "Reader API behaviour: buffering, partial reads and allocations."),
    ("TestBodyReadBadTrailer and TestFinalChunkedBodyReadEOF", 2, "A reader API and a response body."),
    ("Benchmarks in serve_test.go", 5, "Not tests. They assert nothing."),
):
    skip(test, count, why)

names = [case["name"] for case in cases]
assert len(set(names)) == len(names), [n for n in names if names.count(n) > 1]
out = Path(__file__).with_name("cases.json")
out.write_text(json.dumps(cases, indent=1, ensure_ascii=True) + "\n")
Path(__file__).with_name("skipped.json").write_text(json.dumps(skipped, indent=1) + "\n")
kinds = {}
for case in cases:
    kinds[case["kind"]] = kinds.get(case["kind"], 0) + 1
adapted = sum("adapted" in case for case in cases)
print(f"{len(cases)} cases ({len(cases) - adapted} with Go's bytes, {adapted} adapted) from {PIN}")
print(", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
print(f"{len(skipped)} skipped groups, {sum(s['cases'] for s in skipped)} candidate cases")
