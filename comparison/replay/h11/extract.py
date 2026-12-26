"""Rebuild cases.json from h11's own tests at the pinned commit.

h11 is a Python HTTP/1.1 library with no I/O of its own. Its tests feed bytes
to a reader or to a Connection and check the events that come out, or that an
error is raised. This script reads the byte literals from the test source
with Python's ast module. It imports nothing from h11 and runs no test.

    python comparison/replay/h11/extract.py [--check] [path-to-h11-tree]

The default tree is comparison/sources/h11. This script reads files only.
"""
import ast
import base64
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PIN = next(line.split()[2] for line in (ROOT / "evidence/sources.lock").read_text().splitlines()
           if line.startswith("python-hyper/h11 "))
ARGS = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
CHECK = "--check" in sys.argv[1:]
TREE = Path(ARGS[0]) if ARGS else ROOT / "comparison/sources/h11"
TESTS = TREE / "h11/tests"

READER = ("h11's test calls its request reader on these bytes. h11's Connection uses the same reader. "
          "A server built on h11 chooses the reply, usually 400, so no status is recorded.")
CONNECTION = ("h11's test feeds these bytes to a server-side Connection. h11 writes no reply by itself: "
              "the application does.")
WRAP_BODY = ("h11's test gives its chunked body reader only the body. Here it follows "
             "POST /echo HTTP/1.1, Host: example.com and Transfer-Encoding: chunked")
WRAP_HEADERS = ("h11's test calls normalize_and_validate on a list of header pairs. h11 runs the same function "
                "on the headers it reads from the wire. Here the pairs are written out as a POST /echo request "
                "with Host: example.com{body}")

cases = []
skipped = []


def save(name, text):
    """Write a file, or with --check only compare it with what is on disk."""
    path = HERE / name
    if not CHECK:
        path.write_text(text + "\n")
    elif not path.exists() or path.read_text() != text + "\n":
        raise SystemExit(f"{path.relative_to(ROOT)} is not what this script builds from the pinned source")


def link(file, lo, hi):
    return f"https://github.com/python-hyper/h11/blob/{PIN}/h11/tests/{file}#L{lo}" + (f"-L{hi}" if hi != lo else "")


def code(file, lo, hi):
    """Permalink to h11's own code, for a note."""
    return f"https://github.com/python-hyper/h11/blob/{PIN}/h11/{file}#L{lo}-L{hi}"


class Module:
    def __init__(self, name):
        self.name = name
        self.tree = ast.parse((TESTS / name).read_text())
        self.functions = {node.name: node for node in self.tree.body if isinstance(node, ast.FunctionDef)}

    def function(self, name):
        node = self.functions[name]
        return node, node.lineno, node.end_lineno

    def literals(self, name):
        """Every bytes or str constant in a test function."""
        return [node.value for node in ast.walk(self.functions[name])
                if isinstance(node, ast.Constant) and isinstance(node.value, (bytes, str))]

    def has(self, name, *fragments):
        """Stop unless each fragment is a literal, or part of one, in the function."""
        found = self.literals(name)
        for fragment in fragments:
            if not any(isinstance(value, type(fragment)) and fragment in value for value in found):
                raise SystemExit(f"{self.name}: {name} has no literal {fragment!r}")


def value(node):
    """The value of a constant expression: literals joined with + and repeated with *."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return value(node.left) + value(node.right)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return value(node.left) * value(node.right)
    raise ValueError(ast.dump(node))


def raises(parents):
    """True when a call sits inside `with pytest.raises(...)`."""
    return any(isinstance(node, ast.With) and "pytest.raises" in ast.unparse(node.items[0].context_expr)
               for node in parents)


def calls(function, name):
    """(call node, enclosing nodes) for each call of a helper in a function, in source order."""
    found = []

    def walk(node, parents):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Name) and child.func.id == name:
                found.append((child, parents + [node]))
            walk(child, parents + [node])
    walk(function, [])
    return sorted(found, key=lambda item: (item[0].lineno, item[0].col_offset))


def body(data):
    try:
        return {"request": data.decode("ascii")}
    except UnicodeDecodeError:
        return {"requestBase64": base64.b64encode(data).decode()}


def show(data, limit=40):
    text = json.dumps(data.decode("latin-1"), ensure_ascii=True)
    return text if len(text) <= limit else text[:limit - 4] + '..."'


def add(name, file, lo, hi, kind, data, expect, adapted=None, parts=None, **extra):
    case = {"name": name, "source": link(file, lo, hi), "kind": kind,
            **({"requestParts": parts} if parts else body(data)), **extra}
    if adapted:
        case["adapted"] = adapted
    case["h11"] = expect
    cases.append(case)


def skip(file, tests, why, part=None, cases=1):
    """Leave out tests of a file, one entry for each. part names what is left out of a test we took cases from."""
    functions = Module(file).functions
    for test in tests:
        if test not in functions:
            raise SystemExit(f"{file} has no test named {test}")
        node = functions[test]
        skipped.append({"test": f"{file}::{test}" + (f" ({part})" if part else ""),
                        "source": link(file, node.lineno, node.end_lineno), "cases": cases, "why": why})


def check_every_test():
    """Stop if a test function of h11 is neither a case nor in skipped.json."""
    taken = {case["name"].split(" ")[0] for case in cases}
    left = {entry["test"] for entry in skipped}
    for path in sorted(TESTS.glob("test_*.py")):
        for test in Module(path.name).functions:
            name = f"{path.name}::{test}"
            if test.startswith("test_") and (name in taken) == (name in left):
                raise SystemExit(f"{name} is {'both taken and skipped' if name in taken else 'neither taken nor skipped'}")


def reader(rejected, note, **more):
    return {"level": "parser", "rejected": rejected, "note": note + " " + READER, **more}


# --- test_io.py -----------------------------------------------------------------

def io_tests():
    module = Module("test_io.py")
    kinds = {b"HEAD /foo HTTP/1.0\r\nSome: header\r\n\r\n": "request-line", b"HEAD /foo HTTP/1.0\r\n\r\n": "request-line"}

    # SIMPLE_CASES is a module-level list. Its first entry is the only request.
    [simple] = [node for node in module.tree.body if isinstance(node, ast.Assign)
                and node.targets[0].id == "SIMPLE_CASES"]
    entry = simple.value.elts[0]
    if ast.unparse(entry.elts[0]) != "(CLIENT, IDLE)":
        raise SystemExit("SIMPLE_CASES no longer starts with the request")
    data = value(entry.elts[2])
    add("test_io.py::test_readers_simple (GET /a)", "test_io.py", entry.lineno, entry.end_lineno, "other", data,
        reader(False, "The reader returns a Request event for this plain request, also when it arrives one "
                      "byte at a time."))

    def reader_calls(test, title):
        function, _, _ = module.function(test)
        seen = {}
        for call, parents in calls(function, "tr"):
            if ast.unparse(call.args[0]) != "READERS[CLIENT, IDLE]":
                continue  # A response, read as a client would.
            try:
                data = bytes(value(call.args[1]))
            except ValueError:
                continue  # Built in a loop. Handled by hand below.
            rejected = raises(parents)
            if data in seen:
                skip("test_io.py", [test], f"Same bytes as line {seen[data]} of the same test.", f"line {call.lineno}")
                continue
            seen[data] = call.lineno
            outer = next((node for node in reversed(parents) if isinstance(node, ast.With)), call) if rejected else call
            yield title(data, rejected), outer.lineno, outer.end_lineno, data, rejected

    notes = {
        b"HEAD /foo HTTP/1.0\r\nSome: header\r\n\r\n": "An HTTP/1.0 request. The reader returns a Request event.",
        b"HEAD /foo HTTP/1.0\r\n\r\n": "An HTTP/1.0 request with no header fields. The reader returns a Request event.",
        b"HEAD /foo HTTP/1.1\r\n  folded: line\r\n\r\n": "The first header line starts with spaces. The reader raises.",
        b"HEAD /foo HTTP/1.1\r\nfoo  : line\r\n\r\n": "Spaces between a field name and the colon. The reader raises.",
        b"HEAD /foo HTTP/1.1\r\nfoo\t: line\r\n\r\n": "A tab between a field name and the colon. The reader raises.",
        b"HEAD /foo HTTP/1.1\r\n: line\r\n\r\n": "An empty field name. The reader raises.",
    }
    for title, lo, hi, data, rejected in reader_calls(
            "test_readers_unusual", lambda data, rejected: f"test_io.py::test_readers_unusual ({show(data)})"):
        if data.startswith(b"HEAD /foo HTTP/1.1\r\nHost: example.com\r\nSome: multi-line"):
            note = ("Obsolete line folding: header values continued on lines that start with a space or a tab. "
                    "The reader joins them and returns a Request event.")
            kind = "headers"
        else:
            note = notes[data]
            kind = kinds.get(data, "headers")
        add(title, "test_io.py", lo, hi, kind, data, reader(rejected, note))

    for test, kind, note in (
            ("test_reject_garbage_after_response_line", "request-line",
             "Text after the version on the request line. The reader raises. (The test's name says response, "
             "but it reads a request.)"),
            ("test_reject_garbage_in_header_line", "headers", "A NUL in a header value. The reader raises."),
            ("test_allow_some_garbage_in_cookies", "headers",
             "The byte 0x01 in a header value. The reader accepts it, for compatibility.")):
        for title, lo, hi, data, rejected in reader_calls(test, lambda data, rejected: f"test_io.py::{test}"):
            add(title, "test_io.py", lo, hi, kind, data, reader(rejected, note))

    function, lo, hi = module.function("test_reject_non_vchar_in_path")
    module.has("test_reject_non_vchar_in_path", b"\x00\x20\x7f\xee", b"HEAD /", b" HTTP/1.1\r\nHost: foobar\r\n\r\n")
    for bad in b"\x00\x20\x7f\xee":
        data = b"HEAD /" + bytes([bad]) + b" HTTP/1.1\r\nHost: foobar\r\n\r\n"
        add(f"test_io.py::test_reject_non_vchar_in_path (0x{bad:02x})", "test_io.py", lo, hi, "request-line", data,
            reader(True, f"The byte 0x{bad:02x} in the request target. The reader raises. The test builds the "
                         "four inputs in a loop. This script builds them the same way."))

    function, _, _ = module.function("test_ChunkedReader")
    prefix = b"POST /echo HTTP/1.1\r\nHost: example.com\r\nTransfer-Encoding: chunked\r\n\r\n"
    chunk_notes = [
        "A last chunk alone. The reader ends the message.",
        "A last chunk and a trailer field. The reader ends the message and keeps the trailer.",
        "Two chunks, a last chunk and a trailer field.",
        "Two chunks and a last chunk.",
        "A chunk size in mixed-case hex (aA).",
        "A chunk size of 100 digits. The reader refuses a size of more than 20 hex digits.",
        "A NUL after the chunk size. The reader raises.",
        "Chunk extensions on both chunks. The reader skips them.",
        "Spaces and a tab after the chunk size. The reader accepts them.",
        "Chunk data followed by two bytes that are not CRLF. The reader raises.",
        "Chunk data followed by CR and a byte that is not LF. The reader raises.",
        "Chunk data followed by a byte that is not CR, then LF. The reader raises.",
    ]
    found = calls(function, "t_body_reader")
    if len(found) != len(chunk_notes):
        raise SystemExit(f"test_ChunkedReader has {len(found)} cases, not {len(chunk_notes)}")
    for (call, _), note in zip(found, chunk_notes):
        if ast.unparse(call.args[0]) != "ChunkedReader":
            raise SystemExit("test_ChunkedReader calls another reader")
        data = bytes(value(call.args[1]))
        expected = ast.unparse(call.args[2])
        rejected = "LocalProtocolError" in expected
        if not rejected and "EndOfMessage" not in expected:
            raise SystemExit("a chunked case that neither ends nor raises")
        add(f"test_io.py::test_ChunkedReader line {call.lineno} ({show(data, 30)})", "test_io.py",
            call.lineno, call.end_lineno, "framing", prefix + data,
            {"level": "parser", "rejected": rejected, "inferred": ["rejected"],
             "note": note + " h11's Connection uses the same reader for a chunked request body."},
            adapted=WRAP_BODY)
    skip("test_io.py", ["test_ContentLengthReader", "test_Http10Reader"],
         "A body of a known length and a body that runs to the end of the stream. They hold no bytes that "
         "could be refused.")
    skip("test_io.py", ["test_writers_simple", "test_writers_unusual", "test_ContentLengthWriter", "test_ChunkedWriter",
                        "test_Http10Writer", "test_host_comes_first"], "It writes messages. It reads none.")
    skip("test_io.py", ["test_reject_garbage_after_request_line"],
         "It reads a response, as a client would. (The test's name says request, but the bytes are a status line.)")
    skip("test_io.py", ["test_readers_simple"], "They are responses, read as a client would.", "all entries but the first",
         len(simple.value.elts) - 1)
    skip("test_io.py", ["test_readers_unusual"], "They are responses, read as a client would.",
         "the calls for READERS[SERVER, SEND_RESPONSE]",
         sum(ast.unparse(call.args[0]) != "READERS[CLIENT, IDLE]"
             for call, _ in calls(module.function("test_readers_unusual")[0], "tr")))
    skip("test_io.py", ["test__obsolete_line_fold_bytes"],
         "It calls the line folding helper on a list. test_readers_unusual sends folded lines.")


# --- test_connection.py ---------------------------------------------------------

def connection_tests():
    module = Module("test_connection.py")
    file = "test_connection.py"

    def case(test, title, kind, pieces, expect, **extra):
        _, lo, hi = module.function(test)
        module.has(test, *pieces)
        add(f"{file}::{test}" + (f" ({title})" if title else ""), file, lo, hi, kind, b"".join(pieces), expect, **extra)

    def conn(note, **fields):
        return {**fields, "note": note + " " + CONNECTION}

    case("test_chunk_boundaries", None, "framing",
         [b"POST / HTTP/1.1\r\nHost: example.com\r\nTransfer-Encoding: chunked\r\n\r\n", b"5\r\nhello\r\n",
          b"5\r\nhel", b"l", b"o\r\n", b"5\r\nhello", b"\r\n", b"0\r\n\r\n"],
         conn("A chunked request fed in eight pieces. h11 returns the Request, each piece of data and "
              "EndOfMessage. The pieces are sent here as one write.", rejected=False, served=1, refused=0, inferred=["served", "refused"]))
    case("test_server_talking_to_http10_client", "GET", "persistence", [b"GET / HTTP/1.0\r\n\r\n"],
         conn("An HTTP/1.0 request with no Host. h11 returns the Request and EndOfMessage, and the client's state "
              "is MUST_CLOSE. The reply h11 then writes carries Connection: close.",
              rejected=False, served=1, closes=True, connection=["close"], refused=0, inferred=["served", "refused", "closes"]))
    case("test_server_talking_to_http10_client", "POST with Content-Length", "persistence",
         [b"POST / HTTP/1.0\r\nContent-Length: 10\r\n\r\n1", b"234567890"],
         conn("An HTTP/1.0 POST with a body of 10 bytes, fed in two pieces. h11 returns the Request, the data and "
              "EndOfMessage, and the client's state is MUST_CLOSE.",
              rejected=False, served=1, closes=True, refused=0, inferred=["served", "refused", "closes"]))
    _, lo, hi = module.function("test_max_incomplete_event_size_countermeasure")
    module.has("test_max_incomplete_event_size_countermeasure", b"GET / HTTP/1.0\r\nEndless: ", b"a")
    add(f"{file}::test_max_incomplete_event_size_countermeasure (endless header)", file, lo, hi, "limits", None,
        conn("A header value that never ends. With the default limit of 16 KiB on an incomplete event h11 raises "
             "RemoteProtocolError.", rejected=True),
        adapted="the test feeds 1024 bytes of 'a' in a loop until h11 raises. Here 64 KiB are sent and then nothing",
        parts=[{"text": "GET / HTTP/1.0\r\nEndless: "}, {"repeat": "a", "count": 65536}])
    skip(file, ["test_max_incomplete_event_size_countermeasure"],
         "They set max_incomplete_event_size to 100, 4000 or 5000 and check h11's buffer accounting.",
         "the other four parts", 4)
    three = [b"GET /1 HTTP/1.1\r\nHost: a.com\r\nContent-Length: 5\r\n\r\n12345"
             b"GET /2 HTTP/1.1\r\nHost: a.com\r\nContent-Length: 5\r\n\r\n67890"
             b"GET /3 HTTP/1.1\r\nHost: a.com\r\n\r\n"]
    case("test_pipelining", None, "persistence", three,
         conn("Three requests in one write, two of them GET with a body. h11 returns them one at a time as the "
              "application answers each.", rejected=False, served=3, refused=0, inferred=["served", "refused"]))
    case("test_pipelined_close", None, "persistence",
         [b"GET /1 HTTP/1.1\r\nHost: a.com\r\nContent-Length: 5\r\n\r\n12345"
          b"GET /2 HTTP/1.1\r\nHost: a.com\r\nContent-Length: 5\r\n\r\n67890"],
         conn("Two requests and then the end of the stream. h11 returns both, then ConnectionClosed, and the "
              "application can still answer both.", rejected=False, served=2, refused=0, inferred=["served", "refused"]), closeWrite=True)
    case("test_errors", "gibberish", "request-line", [b"gibberish\r\n\r\n"],
         conn("Not a request line. h11 raises RemoteProtocolError. The test then sends a 400 by hand, to which "
              "h11 adds Connection: close.", rejected=True, closes=True, inferred=["closes"]))
    case("test_connection_drop", None, "request-line", [b"GET /"],
         conn("The stream ends inside the request line. h11 raises RemoteProtocolError.", rejected=True),
         closeWrite=True)
    case("test_empty_request", None, "request-line", [b"\r\n"],
         conn("An empty line where a request line should be. h11 raises RemoteProtocolError.", rejected=True))
    function, lo, hi = module.function("test_early_detection_of_invalid_request")
    [params] = [decorator for decorator in function.decorator_list if "parametrize" in ast.unparse(decorator)]
    for element in params.args[1].elts:
        data = bytes(value(element))
        what = "The start of a TLS ClientHello" if data[0] == 0x16 else f"The single byte 0x{data[0]:02x}"
        add(f"{file}::test_early_detection_of_invalid_request ({show(data)})", file, params.lineno, hi,
            "request-line", data,
            conn(f"{what}. h11 raises RemoteProtocolError before it has seen a line ending.", rejected=True))
    module.has("test_HEAD_framing_headers", b" / HTTP/", b"\r\n", b"Host: example.com\r\n\r\n", b"GET", b"HEAD",
               b"1.1", b"1.0")
    _, lo, hi = module.function("test_HEAD_framing_headers")
    for method in (b"GET", b"HEAD"):
        for version in (b"1.1", b"1.0"):
            data = method + b" / HTTP/" + version + b"\r\n" + b"Host: example.com\r\n\r\n"
            add(f"{file}::test_HEAD_framing_headers ({method.decode()} HTTP/{version.decode()})", file, lo, hi,
                "other", data,
                conn("h11 returns a Request and EndOfMessage. The test is about the reply's framing fields, which "
                     "h11 picks the same way for GET and HEAD. The test builds the request from a method and a "
                     "version. This script builds it the same way.", rejected=False, served=1, refused=0, inferred=["served", "refused"]))
    case("test_special_exceptions_for_lost_connection_in_message_body", "Content-Length", "framing",
         [b"POST / HTTP/1.1\r\nHost: example.com\r\nContent-Length: 100\r\n\r\n", b"12345"],
         conn("The stream ends after 5 of 100 body bytes. h11 has returned the Request and the data, and now "
              "raises RemoteProtocolError.", rejected=True, bodyError=True), closeWrite=True)
    case("test_special_exceptions_for_lost_connection_in_message_body", "chunked", "framing",
         [b"POST / HTTP/1.1\r\nHost: example.com\r\nTransfer-Encoding: chunked\r\n\r\n", b"8\r\n012345"],
         conn("The stream ends inside a chunk. h11 has returned the Request and the data, and now raises "
              "RemoteProtocolError.", rejected=True, bodyError=True), closeWrite=True)
    skip(file, ["test_Connection_basics_and_content_length", "test_chunked", "test_reuse_simple", "test_100_continue",
                "test_automagic_connection_close_handling", "test_close_simple", "test_close_different_states"],
         "Both sides are h11 objects. The request bytes are written by h11's own client, not given in the test.")
    skip(file, ["test_protocol_switch"], "CONNECT and Upgrade handed to the application. Our example does neither.")
    skip(file, ["test_client_talking_to_http10_server", "test_automatic_transfer_encoding_in_response", "test_sendfile",
                "test_empty_response", "test_early_detection_of_invalid_response", "test_408_request_timeout"],
         "It reads or writes responses. Any request in it is a plain GET.")
    skip(file, ["test__keep_alive", "test__body_framing", "test_idle_receive_nothing"],
         "It tests a helper or an idle object, with no request bytes.")


# --- test_headers.py and test_events.py ---------------------------------------------

def header_tests():
    module = Module("test_headers.py")
    function, _, _ = module.function("test_normalize_and_validate")
    shared = (f"The shared code is {code('_headers.py', 171, 205)}, reached from {code('_readers.py', 86, 88)}.")
    taken = 0
    for call, parents in calls(function, "normalize_and_validate"):
        pairs = [(value(pair.elts[0]), value(pair.elts[1])) for pair in call.args[0].elts]
        names = {name.lower() if isinstance(name, str) else name for name, _ in pairs}
        if any(isinstance(val, bytes) for _, val in pairs):
            continue
        if names == {"content-length"}:
            kind = "Content-Length"
        elif names == {"transfer-encoding"}:
            kind = "Transfer-Encoding"
        else:
            continue  # Name and value syntax, checked by this function only for messages h11 writes.
        rejected = raises(parents)
        lines = b"".join(f"{name}: {val}\r\n".encode() for name, val in pairs)
        head = b"POST /echo HTTP/1.1\r\nHost: example.com\r\n" + lines + b"\r\n"
        tail = b""
        with_body = ""
        if not rejected and kind == "Transfer-Encoding":
            tail = b"0\r\n\r\n"
            with_body = " and an empty chunked body (0 CRLF CRLF) so that the request is whole"
        elif not rejected and pairs[0][1].strip(" ,0"):
            tail = b"x" * int(pairs[0][1])
            with_body = f" and a body of {int(pairs[0][1])} byte so that the request is whole"
        outer = next((node for node in reversed(parents) if isinstance(node, ast.With)), call) if rejected else call
        expect = {"level": "parser", "rejected": rejected, "inferred": ["rejected"]}
        shown = ", ".join(f"{name}: {val if len(val) < 12 else val[:4] + '...'}" for name, val in pairs)
        if kind == "Transfer-Encoding" and rejected:
            # The two lines after the with block assert the hint.
            after = ast.get_source_segment((TESTS / "test_headers.py").read_text(), function).split("\n")
            if "error_status_hint == 501" not in after[outer.end_lineno - function.lineno + 1]:
                raise SystemExit("a Transfer-Encoding case without the 501 hint")
            expect.update(status=501, inferred=["rejected", "status"])
            expect["note"] = ("A transfer coding other than chunked. h11 raises with error_status_hint 501, the "
                              "status it suggests to the application. h11 sends nothing by itself. " + shared)
        elif rejected:
            expect["note"] = "h11 raises for this Content-Length. " + shared
        else:
            expect["note"] = f"h11 accepts this {kind} and keeps one value. " + shared
        add(f"test_headers.py::test_normalize_and_validate ({shown})", "test_headers.py", outer.lineno,
            outer.end_lineno, "framing", head + tail, expect, adapted=WRAP_HEADERS.format(body=with_body))
        taken += 1
    if taken != 13:
        raise SystemExit(f"test_normalize_and_validate gave {taken} framing cases, not 13")
    total = len(calls(function, "normalize_and_validate"))
    skip("test_headers.py", ["test_normalize_and_validate"],
         "The function checks names and values only for messages h11 writes. Bytes read from the wire go through "
         "the reader's own pattern, which test_io.py covers.", "name and value syntax", total - taken)
    skip("test_headers.py", ["test_get_set_comma_header", "test_has_100_continue"], "It tests helpers on parsed headers.")

    module = Module("test_events.py")
    _, lo, hi = module.function("test_events")
    module.has("test_events", "GET", "/", "a", "b", "hOSt", "example.com", "Host", "1.1", "1.0")
    shared = (f"The check is in the Request event ({code('_events.py', 107, 119)}), which h11's reader builds for "
              "every request it reads.")
    wrap = ("h11's test builds a Request event from a method, a target, a header list and a version. "
            "Here the same request is written out as bytes")
    for title, data, rejected, kind, note in (
            ("HTTP/1.1 without Host", b"GET / HTTP/1.1\r\na: b\r\n\r\n", True, "host", "An HTTP/1.1 request with no Host. h11 raises."),
            ("HTTP/1.0 without Host", b"GET / HTTP/1.0\r\na: b\r\n\r\n", False, "host", "An HTTP/1.0 request with no Host. h11 accepts it."),
            ("hOSt", b"GET / HTTP/1.1\r\na: b\r\nhOSt: example.com\r\n\r\n", False, "host", "A Host field name in mixed case. h11 accepts it."),
            ("two Host, HTTP/1.1", b"GET / HTTP/1.1\r\nHost: a\r\nHost: a\r\n\r\n", True, "host", "Two Host lines with the same value. h11 raises."),
            ("two Host, HTTP/1.0", b"GET / HTTP/1.0\r\nHost: a\r\nHost: a\r\n\r\n", True, "host", "Two Host lines with the same value, on HTTP/1.0. h11 raises.")):
        add(f"test_events.py::test_events ({title})", "test_events.py", lo, hi, kind, data,
            {"level": "parser", "rejected": rejected, "inferred": ["rejected"], "note": note + " " + shared},
            adapted=wrap)
    skip("test_events.py", ["test_events"],
         "The header values are checked only for events the application builds. The bad target bytes are the four "
         "that test_io.py::test_reject_non_vchar_in_path sends. A method with spaces cannot be written on the wire "
         "without becoming another request line.", "header value, target and method syntax", 11)
    skip("test_events.py", ["test_intenum_status_code", "test_header_casing"],
         "It tests fields of an event object, with no request bytes.")
    for path in ("test_against_stdlib_http.py", "test_state.py", "test_receivebuffer.py", "test_util.py", "test_helpers.py"):
        skip(path, [test for test in Module(path).functions if test.startswith("test_")],
             "It runs h11 against Python's own HTTP client or server over a socket. The requests are written by "
             "urllib or by h11, not given in the test." if "stdlib" in path else
             "It tests the state machine, the buffer or a helper, with no request bytes to refuse or accept.")


def main():
    io_tests()
    connection_tests()
    header_tests()
    check_every_test()
    names = [case["name"] for case in cases]
    doubles = sorted({name for name in names if names.count(name) > 1})
    if doubles:
        raise SystemExit(f"duplicate names: {doubles}")
    save("cases.json", json.dumps(cases, indent=1, ensure_ascii=True))
    save("skipped.json", json.dumps(skipped, indent=1))
    adapted = sum("adapted" in case for case in cases)
    print(f"{len(cases)} cases: {len(cases) - adapted} with the test's own bytes, {adapted} adapted, "
          f"{len(skipped)} skip entries")


if __name__ == "__main__":
    main()
