"""Rebuild cases.json from Kestrel's own tests at the pinned commit.

Request strings are read from the C# source: string literals, [InlineData]
rows, the shared data sets in HttpParsingData.cs and the arguments of
connection.Send(...). The expected reply is read from the arguments of
connection.Receive(...) and ReceiveEnd(...). Where a test builds its input
with LINQ or a loop, this script repeats the same steps and says so.

    python comparison/replay/kestrel/extract.py [--check] [path-to-aspnetcore-tree]

The default tree is comparison/sources/aspnetcore. This script reads files only.
"""
import base64
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from csharp import Source, Unreadable, evaluate  # noqa: E402

ROOT = HERE.parents[2]
PIN = next(line.split()[2] for line in (ROOT / "evidence/sources.lock").read_text().splitlines()
           if line.startswith("dotnet/aspnetcore "))
ARGS = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
CHECK = "--check" in sys.argv[1:]
TREE = Path(ARGS[0]) if ARGS else ROOT / "comparison/sources/aspnetcore"
KESTREL = "src/Servers/Kestrel"
REJECTIONS = {400, 408, 411, 413, 414, 417, 421, 431, 501, 505}
DATES = {"testContext.DateHeaderValue": "<date>", "server.Context.DateHeaderValue": "<date>"}

HOST_EMPTY = ("empty Host value replaced by Host: localhost. Kestrel accepts an empty Host and our servers "
              "refuse it, and this test is not about Host")
HOST_ADDED = "Host: localhost added after the request line, because the test input has no Host field"
COMPLETED = ("Host: localhost and an empty line added, so that a server that waits for the whole head can answer. "
             "Kestrel answers on the request line alone")
JOINED = "the test sends this in {n} writes and reads a reply in between. Here the writes are joined into one"
EXTENSIONS = ("The test context sets EnableChunkedExtensions = true. With Kestrel's own default (false) a "
              "request chunk with an extension gets 400.")
STRICT_LF = ("The test context sets DisableHttp1LineFeedTerminators = true. With Kestrel's own default (false) "
             "a bare LF ends a line.")
PARSER = ("This test calls Kestrel's parser, not a server. The server answers 400 when the parser throws, "
          "but this test does not show a reply.")

cases = []
skipped = []
sources = {}


def save(name, text):
    """Write a file, or with --check only compare it with what is on disk."""
    path = HERE / name
    if not CHECK:
        path.write_text(text + "\n")
    elif not path.exists() or path.read_text() != text + "\n":
        raise SystemExit(f"{path.relative_to(ROOT)} is not what this script builds from the pinned source")


def src(path):
    if path not in sources:
        sources[path] = Source(TREE, f"{KESTREL}/{path}")
    return sources[path]


def link(source, lo, hi):
    return f"https://github.com/dotnet/aspnetcore/blob/{PIN}/{source.path}#L{lo}" + (f"-L{hi}" if hi != lo else "")


def label(value):
    return json.dumps(value, ensure_ascii=True)


def body(data):
    try:
        return {"request": data.decode("ascii")}
    except UnicodeDecodeError:
        return {"requestBase64": base64.b64encode(data).decode()}


def wire(text):
    """The test connection writes strings as ISO-8859-1 (StreamBackedTestConnection.SendAll)."""
    return text.encode("iso-8859-1")


def add(name, source, lo, hi, kind, data, expect, adapted=None, host_subject=False, host="empty", **extra):
    """host says which copy to add: "empty" fills in empty Host values, "add" inserts a Host line after the
    request line, "complete" adds Host and the empty line to a lone request line, None adds no copy."""
    if isinstance(data, str):
        data = wire(data)
    case = {"name": name, "source": link(source, lo, hi), "kind": kind, **body(data), **extra}
    if adapted:
        case["adapted"] = adapted
    case["kestrel"] = expect
    case["_bytes"] = data
    case["_host"] = None if host_subject else host
    cases.append(case)
    return case


def tests_in(source):
    """(name, first line, last line, number of [InlineData] rows) of each xunit test method in a file."""
    found = []
    first = rows = 0
    for line in range(1, len(source.lines)):
        text = source.lines[line]
        if re.match(r"\s*\[(Conditional)?(Fact|Theory)\b", text):
            first = line
        elif first and "[InlineData(" in text:
            rows += 1
        name = re.match(r"\s+public (?:static )?(?:async )?(?:Task|void) (\w+)\(", text)
        if name and first:
            found.append((name.group(1), *source.method(name.group(1))[::2], rows))
            first = rows = 0
    return found


def skip(path, tests, why):
    """Leave out the named tests of a file, or all its tests when tests is None. One entry for each test."""
    source = src(path)
    known = {name: rest for name, *rest in tests_in(source)}
    for test in known if tests is None else tests:
        if test not in known:
            raise SystemExit(f"{path} has no test named {test}")
        first, end, rows = known[test]
        skipped.append({"test": f"{Path(path).stem}.{test}", "source": link(source, first, end),
                        "cases": rows or 1, "why": why})


def skip_file(path, why):
    """Leave out a whole file that sends no request we could replay."""
    source = src(path)
    skipped.append({"test": Path(path).name, "source": link(source, 1, len(source.lines) - 1),
                    "tests": len(tests_in(source)), "why": why})


def check_every_test():
    """Stop if a test method in a file we took cases from is neither a case nor in skipped.json."""
    taken = {re.split(r"[( ]", case["name"])[0] for case in cases}
    left = {entry["test"] for entry in skipped}
    for path in (BAD, CHUNKED, REQUEST, TARGET, PARSE, CONN, MESSAGE):
        for name, *_ in tests_in(src(path)):
            test = f"{Path(path).stem}.{name}"
            if (test in taken) == (test in left):
                raise SystemExit(f"{test} is {'both taken and skipped' if test in taken else 'neither taken nor skipped'}")


def refused(status, note, **more):
    """A reply the test reads with ReceiveEnd: status, Connection: close, then the end of the stream."""
    expect = {"status": status, "closes": True, "served": 1, "connection": ["close"], "note": note, **more}
    if status in REJECTIONS:
        expect["rejected"] = True
    return expect


def data_note(source, member):
    lo, hi = source.member(member)
    return f"The row comes from {member} ({link(source, lo, hi)})."


# --- connection.Send / Receive scripts --------------------------------------------

CALL = (r"\b(?:connection|client)\.(SendAll|Send|ReceiveEnd|Receive|ShutdownSend)\(|\.(CreateConnection)\("
        r"|\bawait (ReceiveBadRequestResponse)\(")


def script(source, lo, hi, env=None, repeat=None):
    """The connections of a functional test, each a list of send, recv and shutdown steps."""
    env = {**DATES, **(env or {})}
    connections = []
    for match, line, args in source.calls(lo, hi, CALL):
        if match.group(2):
            connections.append([])
            continue
        what = match.group(1)
        if match.group(3):
            # BadHttpRequestTests' helper: the status line, Content-Length: 0, Connection: close, then the end.
            status = evaluate(args[1], env)
            connections[-1].append(("recv", f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n", True))
            continue
        if what == "ShutdownSend":
            connections[-1].append(("shutdown",))
            continue
        try:
            text = "\r\n".join(evaluate(arg, env) for arg in args)
        except (Unreadable, TypeError) as error:
            raise SystemExit(f"{source.path}:{line}: cannot read {what} argument: {error}")
        if what in ("Send", "SendAll"):
            for _ in range((repeat or {}).get(line, 1)):
                connections[-1].append(("send", text))
        else:
            connections[-1].append(("recv", text, what == "ReceiveEnd"))
    return connections


def from_script(steps, note, more=None):
    """(request bytes, expectation, extra case keys, adapted text or None) for one connection."""
    sends = [step[1] for step in steps if step[0] == "send"]
    received = "".join(step[1] for step in steps if step[0] == "recv")
    codes = [int(code) for code in re.findall(r"HTTP/1\.1 (\d{3})", received)]
    finals = [code for code in codes if code >= 200]
    extra = {}
    adapted = None
    request = "".join(sends)
    first_recv = next((n for n, step in enumerate(steps) if step[0] == "recv"), len(steps))
    later_sends = [step[1] for step in steps[first_recv:] if step[0] == "send"]
    if later_sends and codes[:1] == [100] and steps[first_recv][1].startswith("HTTP/1.1 100 Continue"):
        # The test waits for 100 Continue and then writes the body. The runner does the same.
        request = "".join(step[1] for step in steps[:first_recv] if step[0] == "send")
        extra["continueBody"] = "".join(later_sends)
    elif later_sends:
        adapted = JOINED.format(n=len(sends))
    shutdown = any(step[0] == "shutdown" for step in steps)
    if shutdown:
        extra["closeWrite"] = True
    expect = {}
    inferred = []
    if finals:
        expect["status"] = finals[0]
        if finals[0] < 300:
            expect["statusFrom"] = "handler"
            expect["rejected"] = False
        elif finals[0] in REJECTIONS:
            expect["rejected"] = True
        expect["served"] = len(finals)
        expect["refused"] = sum(code in REJECTIONS for code in finals)
        at = received.index(f"HTTP/1.1 {finals[0]}")
        end = received.find("\r\n\r\n", at)
        if end >= 0:
            fields = [line.partition(":") for line in received[at:end].split("\r\n")[1:]]
            expect["connection"] = [token.strip().lower() for name, _, value in fields
                                    if name.lower() == "connection" for token in value.split(",")]
    else:
        expect["served"] = 0
        expect["rejected"] = True
    interim = [code for code in codes if code < 200]
    if interim:
        expect["interim"] = interim
    last = [step for step in steps if step[0] == "recv"][-1]
    if last[2] and not shutdown:
        expect["closes"] = True
    elif not last[2] and not shutdown and finals:
        # The last reply the test reads has a whole head and no Connection: close.
        tail = received[received.rindex(f"HTTP/1.1 {finals[-1]}"):]
        if "\r\n\r\n" in tail and "connection: close" not in tail.lower():
            expect["closes"] = False
            inferred.append("closes")
    if inferred:
        expect["inferred"] = inferred
    expect["note"] = note
    expect.update(more or {})
    return wire(request), expect, extra, adapted


def functional(path, test, kind, note, rows=None, env=None, repeat=None, name=None, more=None,
               host_subject=False, only=None):
    """Cases from a functional test: one per connection, and per row for a theory."""
    source = src(path)
    first, decl, end = source.method(test)
    cls = Path(path).stem
    if rows == "inline":
        params = source.parameters(decl)
        rows = [(", ".join(label(value) for value in values), dict(zip(params, values)))
                for _, values in source.inline_data(first, decl)]
    for row_label, row_env in rows or [(None, {})]:
        connections = script(source, decl, end, {**(env or {}), **row_env}, repeat)
        for index, steps in enumerate(connections):
            if only is not None and index not in only:
                continue
            if not any(step[0] == "recv" for step in steps):
                raise SystemExit(f"{path}: {test} connection {index + 1} reads no reply")
            data, expect, extra, adapted = from_script(steps, note, more)
            title = f"{cls}.{test}" + (f"({row_label})" if row_label is not None else "")
            if len(connections) > 1:
                title += f" [connection {index + 1}]"
            add(name or title, source, first, end, kind, data, expect, adapted, host_subject, **extra)


# --- shared data sets ---------------------------------------------------------------

DATA = "shared/test/HttpParsingData.cs"


def data_strings(member, first_per_line=False):
    source = src(DATA)
    lo, hi = source.member(member)
    return [value for _, value in source.strings(lo, hi, first_per_line)]


def request_line_valid_sample():
    """A sample of HttpParsingData.RequestLineValidData, which is a product of four lists (3,264 rows).

    Each list is walked once with the other three held at their first usable value.
    """
    source = src(DATA)
    lo, hi = source.member("RequestLineValidData")
    text = source.text[source.span(lo, hi)[0]:source.span(lo, hi)[1]]

    def block(name):
        at = text.index(f"var {name} = new[]")
        return text[at:text.index("};", at)]

    methods = re.findall(r'"([^"]*)"', block("methods"))
    paths = re.findall(r'Tuple\.Create\("([^"]*)", "[^"]*"\)', block("paths"))
    queries = re.findall(r'"([^"]*)"', block("queryStrings"))
    versions = re.findall(r'"([^"]*)"', block("httpVersions"))
    if (len(methods), len(paths), len(queries), len(versions)) != (2, 34, 12, 4):
        raise SystemExit("RequestLineValidData is not the product this script expects")
    if '$"{method} {path.Item1}{queryString} {httpVersion}\\r\\n"' not in text:
        raise SystemExit("RequestLineValidData builds its lines differently now")
    rows = []
    for path in paths:
        rows.append((methods[0], path, queries[0], versions[1]))
    for query in queries[1:]:
        rows.append((methods[0], paths[0], query, versions[1]))
    for version in (versions[0], versions[2], versions[3]):
        rows.append((methods[0], paths[0], queries[0], version))
    rows.append((methods[1], paths[0], queries[0], versions[1]))
    total = len(methods) * len(paths) * len(queries) * len(versions)
    return [(f"{method} {path}{query} {version}\r\n", path) for method, path, query, version in rows], total


def authority(target):
    """The Host value that matches a request target: its authority without userinfo."""
    match = re.match(r"https?://([^/?#]*)", target)
    if not match:
        return "localhost"
    return match.group(1).rpartition("@")[2] or "localhost"


def uri_host(url):
    """What RequestTests.CanHandleRequestsWithUrlInAbsoluteForm computes: Uri.Authority, plus the port when default."""
    scheme, rest = url.split("://", 1)
    netloc = re.match(r"[^/?#]*", rest).group(0).rpartition("@")[2]
    default = {"http": "80", "https": "443"}[scheme]
    host, sep, port = netloc.rpartition(":") if not netloc.endswith("]") else (netloc, "", "")
    if not sep:
        host, port = netloc, ""
    if port and port != default:
        return f"{host}:{port}"  # Uri.Authority keeps a port that is not the default.
    return f"{host}:{default}"  # IsDefaultPort: the test appends the port.


# --- BadHttpRequestTests.cs ----------------------------------------------------------

BAD = "test/InMemory.FunctionalTests/BadHttpRequestTests.cs"


def bad_request(test, kind, rows, note, status=400, host_subject=False, more=None, host="empty"):
    """A test that calls TestBadRequest(request, "<status> ...", ...). rows: (label, request, extra note, more)."""
    source = src(BAD)
    first, decl, end = source.method(test)
    text = source.text[source.span(decl, end)[0]:source.span(decl, end)[1]]
    if f'"{status} ' not in text or "TestBadRequest(" not in text:
        raise SystemExit(f"{BAD}: {test} does not assert {status} through TestBadRequest")
    for row_label, request, row_note, row_more in rows:
        title = f"BadHttpRequestTests.{test}" + (f"({row_label})" if row_label is not None else "")
        expect = refused(status, " ".join(part for part in (note, row_note) if part), **(more or {}), **(row_more or {}))
        add(title, source, first, end, kind, request, expect, host_subject=host_subject, host=host)


def template(test, env):
    """The request argument of the test's TestBadRequest call, with the row's values put in."""
    source = src(BAD)
    _, decl, end = source.method(test)
    [(_, _, args)] = list(source.calls(decl, end, r"\bTestBadRequest\("))
    return evaluate(args[0], env)


def bad_http_request_tests():
    source = src(BAD)
    data = src(DATA)
    lf_lines = set(data_strings("RequestLineInvalidDataLineFeedTerminator"))
    strict = {"switches": ["DisableHttp1LineFeedTerminators=true"]}

    # InvalidRequestLineData, as BadHttpRequestTests builds it.
    lines = data_strings("RequestLineInvalidData")
    if lines[-1] != "{method} / HTTP/1.0\r\n" and "$\"{method} / HTTP/1.0\\r\\n\"" not in data.text:
        raise SystemExit("RequestLineInvalidData no longer appends the method rows")
    methods = data_strings("MethodWithNonTokenCharData") + data_strings("MethodWithNullCharData")
    rows = [(label(line), line, data_note(data, "RequestLineInvalidData") +
             (" " + STRICT_LF if line in lf_lines else ""), strict if line in lf_lines else None) for line in lines]
    rows += [(label(f"{method} / HTTP/1.0\r\n"), f"{method} / HTTP/1.0\r\n",
              data_note(data, "MethodWithNonTokenCharData"), None) for method in methods]
    for member in ("TargetWithNullCharData", "QueryStringWithNullCharData"):
        rows += [(label(f"GET {target} HTTP/1.1\r\n"), f"GET {target} HTTP/1.1\r\n", data_note(data, member), None)
                 for target in data_strings(member)]
    encoded = [(label(f"GET {target} HTTP/1.1\r\n"), f"GET {target} HTTP/1.1\r\n",
                data_note(data, "TargetWithEncodedNullCharData"), None)
               for target in data_strings("TargetWithEncodedNullCharData")]
    lo, hi = source.member("InvalidRequestLineData")
    built = source.text[source.span(lo, hi)[0]:source.span(lo, hi)[1]]
    for needed in ("HttpParsingData.RequestLineInvalidData", "HttpParsingData.TargetWithEncodedNullCharData",
                   "HttpParsingData.TargetWithNullCharData", '$"GET {target} HTTP/1.1\\r\\n"'):
        if needed not in built:
            raise SystemExit(f"InvalidRequestLineData no longer uses {needed}")
    bad_request("TestInvalidRequestLines", "request-line", rows,
                "The test sends only this line. Kestrel answers 400 with Connection: close and closes.")
    # A percent-encoded NUL is well-formed as far as the line goes, so a server may wait for the rest of the head.
    bad_request("TestInvalidRequestLines", "request-line", encoded,
                "A percent-encoded NUL (%00) in the path. The test sends only this line. Kestrel answers 400 with "
                "Connection: close and closes.", host="complete")

    versions = data_strings("UnrecognizedHttpVersionData")
    bad_request("TestInvalidRequestLinesWithUnrecognizedVersion", "request-line",
                [(label(version), template("TestInvalidRequestLinesWithUnrecognizedVersion", {"httpVersion": version}),
                  data_note(data, "UnrecognizedHttpVersionData"), None) for version in versions],
                "The test sends only this line. Kestrel answers 505 with Connection: close and closes.", status=505,
                host="complete")

    headers = data_strings("RequestHeaderInvalidData", first_per_line=True)
    bad_request("TestInvalidHeaders", "headers",
                [(label(raw), template("TestInvalidHeaders", {"rawHeaders": raw}),
                  data_note(data, "RequestHeaderInvalidData"), None) for raw in headers],
                "Kestrel answers 400 with Connection: close and closes. The input has no Host field, "
                "but Kestrel refuses the header line first.", host="add")

    lo, hi = source.member("BadHeaderDataNames")
    names = [value for _, value in source.strings(lo, hi)]
    bad_request("BadRequestWhenHeaderNameContainsNonASCIIOrNullCharacters", "headers",
                [(label(header), template("BadRequestWhenHeaderNameContainsNonASCIIOrNullCharacters",
                                          {"header": header}), None, None) for header in names],
                "A NUL or a byte above 0x7F in a header name or value. Kestrel answers 400 and closes.", host="add")

    for test, kind, param, note in (
            ("BadRequestIfMethodRequiresLengthButNoContentLengthInHttp10Request", "framing", "method",
             "An HTTP/1.0 POST or PUT with no Content-Length. Kestrel answers 400 and closes."),
            ("BadRequestIfContentLengthInvalid", "framing", "contentLength",
             "A Content-Length that is not a plain number. Kestrel answers 400 and closes.")):
        first, decl, _ = source.method(test)
        bad_request(test, kind, [(label(values[0]), template(test, {param: values[0]}), None, None)
                                 for _, values in source.inline_data(first, decl)], note)

    first, decl, _ = source.method("RejectsIncorrectMethods")
    bad_request("RejectsIncorrectMethods", "request-line",
                [(label(values[0]), template("RejectsIncorrectMethods", {"request": values[0]}),
                  f"The reply carries Allow: {values[1]}.", {"allow": values[1]})
                 for _, values in source.inline_data(first, decl)],
                "The test sends only this line. Kestrel answers 405 with Connection: close and closes.", status=405,
                host="complete")

    bad_request("BadRequestIfHostHeaderMissing", "host", [(None, template("BadRequestIfHostHeaderMissing", {}), None, None)],
                "An HTTP/1.1 request with no Host. Kestrel answers 400 and closes.", host_subject=True)
    bad_request("BadRequestIfMultipleHostHeaders", "host",
                [(None, template("BadRequestIfMultipleHostHeaders", {}), None, None)],
                "Two Host lines with the same value. Kestrel answers 400 and closes.", host_subject=True)

    # HostHeaderInvalidData, as HttpParsingData builds it: each value under both targets, then three port rows.
    lo, hi = data.member("HostHeaderInvalidData")
    built = data.text[data.span(lo, hi)[0]:data.span(lo, hi)[1]]
    values = re.findall(r'^\s+"([^"]*)",?$', built[built.index("invalidHostValues"):built.index("};")], re.M)
    pairs = [(target, value) for value in values for target in ("GET http://contoso.com/", "CONNECT contoso.com")]
    pairs += [tuple(evaluate(arg) for arg in args) for _, _, args in data.calls(lo, hi, r"\bdata\.Add\(")
              if not args[1].startswith("host")]
    if len(values) != 9 or len(pairs) != 21 or 'data.Add("GET http://contoso.com/", host);' not in built:
        raise SystemExit("HostHeaderInvalidData is not built the way this script expects")
    bad_request("BadRequestIfHostHeaderDoesNotMatchRequestTarget", "host",
                [(f"{label(target)}, {label(host)}",
                  template("BadRequestIfHostHeaderDoesNotMatchRequestTarget", {"requestTarget": target, "host": host}),
                  data_note(data, "HostHeaderInvalidData"), None) for target, host in pairs],
                "The Host value does not match the authority in the request target. Kestrel answers 400 and closes.",
                host_subject=True)

    functional(BAD, "CanOptOutOfBadRequestIfHostHeaderDoesNotMatchRequestTarget", "host",
               "With AllowHostHeaderOverride = true Kestrel serves the request and takes the host from the target. "
               "The test reads the 200 status line. With Kestrel's own default (false) this is a 400.",
               rows="inline", more={"switches": ["AllowHostHeaderOverride=true"]}, host_subject=True)

    for test in ("BadRequestFor10BadHostHeaderFormat", "BadRequestFor11BadHostHeaderFormat"):
        bad_request(test, "host", [(None, template(test, {}), None, None)],
                    "A Host value that is not a host. Kestrel answers 400 and closes.", host_subject=True)

    functional(BAD, "BadRequestLogsAreNotHigherThanDebug", "request-line",
               "A target that is only a question mark. Kestrel answers 400 with Connection: close and closes.",
               )
    functional(BAD, "TestRequestSplitting", "request-line",
               "A CR and a NUL inside the request target. The test reads a 400 status line.")

    first, decl, end = source.method("BadRequestForHttp2")
    preface_src = src("Core/src/Internal/Http2/Http2Connection.cs")
    [(preface_line, preface)] = [(line, value) for line, value in
                                 preface_src.strings(*preface_src.member("ClientPreface")[:1] * 2) or
                                 preface_src.strings(40, 45) if value.startswith("PRI ")] or [(0, "")]
    if preface != "PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n" or "Http2Connection.ClientPreface" not in source.lines[decl + 9]:
        raise SystemExit("BadRequestForHttp2 or the HTTP/2 preface changed")
    add("BadHttpRequestTests.BadRequestForHttp2", source, first, end, "request-line", preface,
        {"rejected": True, "served": 0, "closes": True, "goaway": "HTTP_1_1_REQUIRED",
         "note": "The HTTP/2 client preface. Kestrel answers with an HTTP/2 GOAWAY frame (HTTP_1_1_REQUIRED), "
                 f"not an HTTP/1.1 reply, and closes. The preface bytes are in {link(preface_src, preface_line, preface_line)}."})

    bad_request("BadRequestForAbsoluteFormTargetWithNonAsciiChars", "request-line",
                [(None, template("BadRequestForAbsoluteFormTargetWithNonAsciiChars", {}), None, None)],
                "Three 0xFF bytes in an absolute-form target. The test sends only this line. Kestrel answers 400.",
                host="complete")

    extra = ("Kestrel skips any run of CR and LF bytes before a request line. The test's handler drains the body. "
             "The test half-closes at the end and reads to the end of the stream.")
    functional(BAD, "ExtraLinesBetweenRequestsIgnored", "persistence", extra, rows="inline")
    functional(BAD, "ExtraLinesIgnoredBetweenAdjacentRequests", "persistence", extra)
    functional(BAD, "ExtraLinesAtEndOfConnectionIgnored", "persistence", extra, rows="inline")

    fragments = [(target, version) for target in ("/#", "/a#b?q=v", "/a?q=v#", "/%61#b", "/%61?q=v#")
                 for version in ("HTTP/1.0", "HTTP/1.1")]
    lo, hi = data.member("FragmentRequestTargetData")
    built = data.text[data.span(lo, hi)[0]:data.span(lo, hi)[1]]
    if ('from target in new[] { "/#", "/a#b?q=v", "/a?q=v#", "/%61#b", "/%61?q=v#" }' not in built or
            'from version in new[] { "HTTP/1.0", "HTTP/1.1" }' not in built):
        raise SystemExit("FragmentRequestTargetData changed")
    frag_note = ("A literal # in the request target. Kestrel answers 400 and closes. "
                 "The AllowFragmentInRequestTarget switch (default false) would accept it.")
    bad_request("BadRequestForFragmentInOriginFormTarget", "request-line",
                [(f"{label(target)}, {label(version)}",
                  template("BadRequestForFragmentInOriginFormTarget", {"target": target, "version": version}),
                  data_note(data, "FragmentRequestTargetData"), None) for target, version in fragments], frag_note)
    first, decl, _ = source.method("BadRequestForFragmentInAbsoluteFormTarget")
    inline = [tuple(values) for _, values in source.inline_data(first, decl)]
    bad_request("BadRequestForFragmentInAbsoluteFormTarget", "request-line",
                [(f"{label(target)}, {label(version)}",
                  template("BadRequestForFragmentInAbsoluteFormTarget",
                           {"absoluteTarget": f"http://localhost{target}", "version": version}),
                  None, None) for target, version in fragments + inline], frag_note)


# --- ChunkedRequestTests.cs ----------------------------------------------------------

CHUNKED = "test/InMemory.FunctionalTests/ChunkedRequestTests.cs"


def chunked_request_tests():
    functional(CHUNKED, "RejectsInvalidChunkExtensions", "framing",
               "A malformed chunk extension. Kestrel answers 400 with Connection: close and closes. "
               "The test context allows well-formed extensions (EnableChunkedExtensions = true). "
               "Kestrel's own default refuses these too, because it refuses every extension.", rows="inline")
    functional(CHUNKED, "AllowsValidChunkExtensions", "framing",
               "A well-formed chunk extension. The handler echoes the two body bytes. " + EXTENSIONS,
               rows="inline", more={"switches": ["EnableChunkedExtensions=true"]})
    functional(CHUNKED, "Http10TransferEncoding", "framing",
               "An HTTP/1.0 request with a chunked body. Kestrel decodes it, the handler echoes it, "
               "and Kestrel closes.")
    skip(CHUNKED, ["Http10TransferEncodingPipes"],
         "Same bytes and same expectation as Http10TransferEncoding. Only the handler's reading API differs.")
    functional(CHUNKED, "Http10KeepAliveTransferEncoding", "persistence",
               "An HTTP/1.0 chunked request with Connection: keep-alive, then a second HTTP/1.0 request. "
               "Kestrel keeps the connection for the second and then closes.")
    functional(CHUNKED, "RequestBodyIsConsumedAutomaticallyIfAppDoesntConsumeItFully", "framing",
               "Three pipelined POSTs. The handler reads no body. Kestrel drains each body and serves all three.")
    skip(CHUNKED, ["TrailingHeadersAreParsed", "TrailingHeadersAreParsedWithPipe", "ExtensionsAreIgnored"],
         "The request is built in a loop and the handler counts requests to check each trailer. "
         "ServerConsumesKeepAliveChunkedRequest covers a trailer and AllowsValidChunkExtensions the extensions.")
    skip(CHUNKED, ["TrailingHeadersCountTowardsHeadersTotalSizeLimit", "TrailingHeadersCountTowardsHeaderCountLimit"],
         "The test sets a small Kestrel limit. Our servers have other limits.")
    functional(CHUNKED, "InvalidLengthResultsIn400", "framing",
               "A chunk size that is not hex. Kestrel answers 400 with Connection: close and closes.")
    functional(CHUNKED, "InvalidSizedDataResultsIn400", "framing",
               "Chunk data longer than its size. Kestrel answers 400 with Connection: close and closes.")
    functional(CHUNKED, "ChunkedNotFinalTransferCodingResultsIn400", "framing",
               "Transfer-Encoding whose last coding is not chunked, alone or with Content-Length. "
               "Kestrel answers 400 with Connection: close and closes.")
    functional(CHUNKED, "ClosingConnectionMidChunkPrefixThrows", "framing",
               "The client half-closes inside a chunk size line. Kestrel sends no reply and closes. "
               "The handler sees UnexpectedEndOfRequestContent.", more={"bodyError": True})
    skip(CHUNKED, ["ChunkedRequestCallCancelPendingReadWorks", "ChunkedRequestCallCompleteThrowsExceptionOnRead",
                   "ChunkedRequestCallCompleteDoesNotCauseException", "ChunkedRequestCallCompleteWithExceptionCauses500"],
         "It tests the handler's body reader API, not what the server accepts.")
    functional(CHUNKED, "MultiReadWithInvalidNewlineAcrossReads", "framing",
               "A chunk extension that ends in CR CR, split over two writes. Kestrel answers 400 and closes. "
               "Kestrel's own default refuses it at the semicolon.")
    functional(CHUNKED, "InvalidNewlineInFirstReadWithPartialChunkExtension", "framing",
               "A bare LF inside a chunk extension. Kestrel answers 400 and closes. "
               "Kestrel's own default refuses it at the semicolon.")
    source = src(CHUNKED)
    _, decl, end = source.method("CloseConnectionAfterProcessingContentLengthPlusChunkedRequest")
    loop = next(n for n in range(decl, end) if "for (var i = 0; i < 2; i++)" in source.lines[n])
    send = next(n for n in range(loop, end) if "connection.Send(" in source.lines[n])
    functional(CHUNKED, "CloseConnectionAfterProcessingContentLengthPlusChunkedRequest", "framing",
               "The same request twice, each with Transfer-Encoding: chunked and Content-Length. Kestrel serves the "
               "first with the chunked framing, answers Connection: close and closes without serving the second. "
               "The test sends the request in a loop of two. This script repeats it.", repeat={send: 2})
    skip(CHUNKED, ["CanKeepProcessingRequestsAfterContentLengthPlusChunkedRequest_WithAppContext"],
         "Same bytes as CloseConnectionAfterProcessingContentLengthPlusChunkedRequest with the AllowKeepAliveAfterCLTE "
         "compatibility switch on, in a separate process. The default behaviour is the case above.")


# --- RequestTests.cs and RequestTargetProcessingTests.cs --------------------------------

REQUEST = "test/InMemory.FunctionalTests/RequestTests.cs"
TARGET = "test/InMemory.FunctionalTests/RequestTargetProcessingTests.cs"


def request_tests():
    source = src(REQUEST)
    first, decl, end = source.method("CanHandleRequestsWithUrlInAbsoluteForm")
    rows = [(label(values[0]), {"requestUrl": values[0], "host": uri_host(values[0])})
            for _, values in source.inline_data(first, decl)]
    functional(REQUEST, "CanHandleRequestsWithUrlInAbsoluteForm", "request-line",
               "An absolute-form target. The handler runs and sees the path and query. The Host value is computed "
               "by the test from the URL (Uri.Authority, plus the port when it is the default). This script "
               "computes the same value.", rows=rows)
    functional(REQUEST, "CanHandleTwoAbsoluteFormRequestsInARow", "request-line",
               "Two pipelined requests with absolute-form targets. Both are served.")
    functional(REQUEST, "Http11KeptAliveByDefault", "persistence",
               "Two pipelined HTTP/1.1 requests. The second says Connection: close. Both are served, then Kestrel closes.")
    functional(REQUEST, "Http10NotKeptAliveByDefault", "persistence",
               "An HTTP/1.0 request with no Connection field. Kestrel serves it, answers Connection: close and closes.")
    functional(REQUEST, "Http10KeepAlive", "persistence",
               "HTTP/1.0 with Connection: keep-alive, then a second HTTP/1.0 request. Kestrel answers the first with "
               "Connection: keep-alive, serves the second and closes.")
    functional(REQUEST, "Http10KeepAliveNotHonoredIfResponseContentLengthNotSet", "persistence",
               "HTTP/1.0 keep-alive is honoured for a reply with a length. The second reply has no length, "
               "so Kestrel answers Connection: close and closes.")
    functional(REQUEST, "Http10KeepAliveHonoredIfResponseContentLengthSet", "persistence",
               "Three HTTP/1.0 requests. The first two ask for keep-alive and get it. The third does not, "
               "and Kestrel closes after it.")
    functional(REQUEST, "Expect100ContinueHonored", "expect",
               "Expect: 100-continue with a body of 11 bytes. Kestrel sends 100 Continue when the handler reads, "
               "then the handler echoes the body.")
    skip(REQUEST, ["Expect100ContinueHonoredWhenMinRequestBodyDataRateIsDisabled"],
         "Same bytes and same expectation as Expect100ContinueHonored. Only a Kestrel rate setting differs.")
    functional(REQUEST, "ZeroContentLengthAssumedOnNonKeepAliveRequestsWithoutContentLengthOrTransferEncodingHeader",
               "framing", "A request with no Content-Length and no Transfer-Encoding has no body, "
               "also when it says Connection: close or is HTTP/1.0.")
    skip(REQUEST, ["ZeroContentLengthAssumedOnNonKeepAliveRequestsWithoutContentLengthOrTransferEncodingHeaderPipeReader"],
         "Same bytes and same expectation as the test without PipeReader in its name.")
    functional(REQUEST, "ConnectionClosesWhenFinReceivedBeforeRequestCompletes", "framing",
               "The client half-closes before the head is complete. Kestrel sends nothing and closes.")
    data = src(DATA)
    lo, hi = data.member("HostHeaderData")
    pairs = re.findall(r'\{ "([^"]*)", "([^"]*)" \}', data.text[data.span(lo, hi)[0]:data.span(lo, hi)[1]])
    if len(pairs) != 14:
        raise SystemExit("HostHeaderData changed")
    functional(REQUEST, "MatchesValidRequestTargetAndHostHeader", "host",
               "A Host value that matches the request target. The test reads the 200 status line. "
               + data_note(data, "HostHeaderData"),
               rows=[(f"{label(request)}, {label(host)}", {"request": request, "hostHeader": host})
                     for request, host in pairs], host_subject=True)
    functional(REQUEST, "ServerConsumesKeepAliveContentLengthRequest", "framing",
               "Two POSTs with bodies. The handler reads neither. Kestrel drains the first body and serves the second.")
    functional(REQUEST, "ServerConsumesKeepAliveChunkedRequest", "framing",
               "A chunked POST with a trailer field, then a second POST. The handler reads neither body. "
               "Kestrel drains the chunked body and its trailer and serves the second.")
    functional(REQUEST, "NonKeepAliveRequestNotConsumedByAppCompletes", "framing",
               "An HTTP/1.0 POST with a body the handler does not read. Kestrel serves it and closes.")
    functional(REQUEST, "Latin1HeaderValueRejectedWhenLatin1OptionIsNotConfigured", "headers",
               "A header value with the byte 0xA3, which is not valid UTF-8. Kestrel answers 400 and closes.")
    functional(REQUEST, "Latin1HeaderValueAcceptedWhenLatin1OptionIsConfigured", "headers",
               "The same header value with RequestHeaderEncodingSelector set to Latin-1. Kestrel serves it. "
               "With Kestrel's own default this is a 400.",
               more={"switches": ["RequestHeaderEncodingSelector=Latin1"]})
    first, decl, end = source.method("TlsOverHttp")
    hello = re.search(r"WriteAsync\(new byte\[\] \{ ([^}]*) \}\)", source.text[slice(*source.span(decl, end))])
    add("RequestTests.TlsOverHttp", source, first, end, "request-line",
        bytes(int(value, 16) for value in hello.group(1).split(", ")),
        refused(400, "The first bytes of a TLS ClientHello on a plain HTTP port. Kestrel answers 400 with "
                     "Connection: close and closes."))
    first, decl, end = source.method("SingleLineFeedIsSupportedAnywhere")
    text = source.text[slice(*source.span(decl, end))]
    lines = ["GET / HTTP/1.1", "Content-Length: 0", "Host: localhost", ""]
    if ('$"GET / HTTP/1.1",' not in text or '"Content-Length: 0",' not in text or '$"Host: localhost",' not in text
            or 'disableHttp1LineFeedTerminators: false' not in text
            or 'var separator = (m & (1 << pos)) != 0 ? "\\n" : "\\r\\n";' not in text):
        raise SystemExit("SingleLineFeedIsSupportedAnywhere changed")
    for mask in range(16):
        request = "".join(line + ("\n" if mask & (1 << pos) else "\r\n") for pos, line in enumerate(lines))
        shown = "".join("L" if mask & (1 << pos) else "C" for pos in range(4))
        add(f"RequestTests.SingleLineFeedIsSupportedAnywhere(mask {mask}: {shown})", source, first, end, "headers",
            request, {"status": 200, "statusFrom": "handler", "rejected": False, "served": 1,
                      "note": "The test ends each of the four lines of the head with CRLF (C) or a bare LF (L), in "
                              "all 16 combinations, and reads a 200 status line each time. It runs with "
                              "DisableHttp1LineFeedTerminators = false, which is Kestrel's own default: "
                              "a bare LF ends a line. This script builds the 16 inputs the same way."})
    skip(REQUEST, ["CanUpgradeRequestWithConnectionKeepAliveUpgradeHeader", "UpgradeRequestIsNotKeptAliveOrChunked",
                   "UpgradedRequestNotConsumedByAppCompletes", "DoesNotEnforceRequestBodyMinimumDataRateOnUpgradedRequest"],
         "The handler upgrades the connection. Our example does not.")
    skip(REQUEST, ["InputCompletionDoesNotReparseUnreadRequestBody"],
         "The handler holds the request open until the client half-closes, and the test counts handler calls. "
         "No reply is read.")
    skip(REQUEST, ["CustomRequestHeaderEncodingSelectorCanBeConfigured"],
         "A UTF-32 header value under a custom decoder setting.")
    skip(REQUEST, ["RequestBodyReadAsyncCanBeCancelled", "RequestBodyPipeReaderDoesZeroByteReads",
                   "ContentLengthReadAsyncPipeReader", "ContentLengthReadAsyncPipeReaderBufferRequestBody",
                   "ContentLengthReadAsyncPipeReaderBufferRequestBodyMultipleTimes",
                   "ContentLengthReadAsyncPipeReaderReadsCompletedBody", "ContentLengthReadAsyncSingleBytesAtATime",
                   "ContentLengthDoesNotConsumeEntireBufferDoesNotThrow",
                   "ContentLengthSwallowedUnexpectedEndOfRequestContentDoesNotResultInWarnings",
                   "ContentLengthRequestCallCancelPendingReadWorks",
                   "ContentLengthRequestCallCompleteThrowsExceptionOnRead",
                   "ContentLengthRequestCallCompleteDoesNotCauseException",
                   "ContentLengthCallCompleteWithExceptionCauses500", "SynchronousReadsDisallowedByDefault",
                   "SynchronousReadsAllowedByOptIn", "SynchronousReadsCanBeDisallowedGlobally",
                   "SynchronousReadsCanBeAllowedGlobally"],
         "It tests how the handler reads a body with a plain Content-Length, not what the server accepts.")
    skip(REQUEST, ["StreamsAreNotPersistedAcrossRequests", "PipesAreNotPersistedAcrossRequests",
                   "ExecutionContextMutationsOfValueTypeDoNotLeakAcrossRequestsOnSameConnection",
                   "ExecutionContextMutationsOfReferenceTypeDoNotLeakAcrossRequestsOnSameConnection",
                   "ExecutionContextMutationsDoNotLeakAcrossAwaits",
                   "ExecutionContextMutationsOfValueTypeFlowIntoButNotOutOfAsyncEvents",
                   "ExecutionContextMutationsOfReferenceTypeFlowThroughAsyncEvents",
                   "ExecutionContextMutationsOfValueTypeFlowIntoButNotOutOfNonAsyncEvents",
                   "AppCanSetTraceIdentifier", "TraceIdentifierIsUnique", "RequestHeadersAreResetOnEachRequest",
                   "HeadersAndStreamsAreReusedAcrossRequests", "ReuseRequestHeaderStrings",
                   "PersistentStateBetweenRequests"],
         "It tests objects the handler sees from one request to the next. The requests are plain.")

    functional(TARGET, "RequestPathIsNotNormalized", "request-line",
               "Percent-encoded bytes and a dot segment in the path. The handler runs.")
    functional(TARGET, "RequestFeatureContainsRawTarget", "request-line",
               "The handler sees the raw target unchanged, dot segments included.", rows="inline")
    functional(TARGET, "EncodedFragmentInRequestTarget_Accepted", "request-line",
               "A percent-encoded # (%23) in the target is served.", rows="inline")
    functional(TARGET, "FragmentInRequestTarget_AcceptedWhenEnabled", "request-line",
               "A literal # in the target, with AllowFragmentInRequestTarget = true. Kestrel serves it. "
               "With Kestrel's own default (false) this is a 400.",
               rows="inline", more={"switches": ["AllowFragmentInRequestTarget=true"]})
    skip(TARGET, ["NonPathRequestTargetSetInRawTarget"], "The test sends OPTIONS * and CONNECT host and reads no reply.")


# --- parser level: HttpParserTests.cs and Http1ConnectionTests.cs ---------------------

PARSE = "Core/test/HttpParserTests.cs"
CONN = "Core/test/Http1/Http1ConnectionTests.cs"
HEAD = ("{what} completed to a whole request: {how}. Kestrel's test gives the parser only the {what}")


def parser_tests():
    source = src(PARSE)
    conn = src(CONN)
    data = src(DATA)

    def parser_case(cls_source, test, row, request, kind, rejected, note, how, what="request line", more=None):
        first, _, end = cls_source.method(test)
        cls = Path(cls_source.path).stem
        expect = {"level": "parser", "rejected": rejected, "inferred": ["rejected"],
                  "note": note + " " + PARSER, **(more or {})}
        add(f"{cls}.{test}({row})", cls_source, first, end, kind, request, expect,
            adapted=HEAD.format(what=what, how=how), host_subject=True)

    sample, total = request_line_valid_sample()
    for line, path in sample:
        host = authority(path)
        parser_case(source, "ParsesRequestLine", label(line), f"{line}Host: {host}\r\n\r\n", "request-line", False,
                    f"The parser accepts this request line. It is one of {len(sample)} rows taken from the "
                    f"{total} in RequestLineValidData: each of its four lists is walked once. "
                    "Http1ConnectionTests.TakeStartLineSetsHttpProtocolProperties accepts the same rows. "
                    + data_note(data, "RequestLineValidData"),
                    f"Host: {host} and an empty line added")
    first, decl, _ = source.method("ParseRequestLineThrowsWhenTargetIsNotFollowedBySpace")
    for _, values in source.inline_data(first, decl):
        parser_case(source, "ParseRequestLineThrowsWhenTargetIsNotFollowedBySpace", label(values[0]),
                    values[0] + "Host: localhost\r\n\r\n", "request-line", True,
                    "No space between the target and the version. The parser throws.",
                    "Host: localhost and an empty line added")
    lf_lines = data_strings("RequestLineInvalidDataLineFeedTerminator")
    for line in lf_lines:
        parser_case(source, "ParseRequestSucceedsOnInvalidRequestLineLineFeedTerminator", label(line),
                    line + "Host: localhost\r\n\r\n", "request-line", False,
                    "A request line that ends in a bare LF. With disableHttp1LineFeedTerminators: false, which is "
                    "Kestrel's own default, the parser accepts it.", "Host: localhost and an empty line added")
        parser_case(source, "ParseRequestLineThrowsOnInvalidRequestLineLineFeedTerminator", label(line),
                    line + "Host: localhost\r\n\r\n", "request-line", True,
                    "The same line with the parser the tests use by default. " + STRICT_LF + " The parser throws.",
                    "Host: localhost and an empty line added",
                    more={"switches": ["DisableHttp1LineFeedTerminators=true"]})
    skip(PARSE, ["ParseRequestLineThrowsOnInvalidRequestLine", "ParseRequestLineThrowsOnNonTokenCharsInCustomMethod",
                 "ParseRequestLineThrowsOnUnrecognizedHttpVersion", "ParseHeadersThrowsOnInvalidRequestHeaders",
                 "ParseHeadersThrowsOnInvalidRequestHeadersWithGratuitouslySplitBuffers"],
         "The same rows are replayed from BadHttpRequestTests, where a server answers them.")
    skip(PARSE, ["ParseRequestLineReturnsFalseWhenGivenIncompleteRequestLines",
                 "ParseRequestLineDoesNotConsumeIncompleteRequestLine", "ParseHeadersReturnsFalseWhenGivenIncompleteHeaders",
                 "ParseHeadersDoesNotConsumeIncompleteHeader", "ParseHeadersConsumesBytesCorrectlyAtEnd",
                 "ParseRequestLineSplitBufferWithoutNewLineDoesNotUpdateConsumed",
                 "ParseHeaderLineIncompleteDataWithGratuitouslySplitBuffers", "ParseHeaderLineIncompleteData",
                 "ParseHeadersWithSplitBufferReturnsFalseWhenGivenIncompleteHeaders",
                 "ParseHeadersWithSplitBuffersReturnsFalseWhenGivenIncompleteHeaders"],
         "The input stops inside a line, so there is neither accept nor reject.")
    skip(PARSE, ["ParseHeadersThrowsOnInvalidRequestHeadersWithGratuitouslySplitBuffersLineFeedTerminator"],
         "The same rows are taken from ParseHeadersThrowsOnInvalidRequestHeadersLineFeedTerminator. "
         "Here the parser gets them one byte at a time.")
    skip(PARSE, ["ParseHeadersWithGratuitouslySplitBuffers", "ParseHeadersWithGratuitouslySplitBuffersQuirkMode",
                 "ParseLargeHeaderLineWithGratuitouslySplitBuffers", "ParseHeaderLineWithSplitBuffers"],
         "Plain header lines, some ending in a bare LF, given to the parser in pieces. The test is about the pieces. "
         "The line endings are covered by the ParseHeaders tests with LineFeed in their names.")
    skip(PARSE, ["ParseHeadersWithSplitBuffersThrowsForSmallHeader", "ParseMultispanHeaderWithCrAtSpanEnd",
                 "ParseRequestLineWithMultiSegmentBufferExtractsCorrectErrorDetail",
                 "ParseHeadersWithMultiSegmentBufferExtractsCorrectErrorDetail",
                 "TryParseRequestLineWithLeadingCrLfExtractsCorrectErrorDetail",
                 "TryParseHeadersWithMultiSpanBuffer_InvalidHeader_ReturnsErrorWithCorrectDetails",
                 "ExceptionDetailNotIncludedWhenLogLevelInformationNotEnabled"],
         "It checks the text or the offsets of the error for a line in pieces. The faults (no colon, a bare CR, "
         "an unknown version) are in the rows from BadHttpRequestTests.")
    skip(PARSE, ["ParseRequestLine_SignalsAcceptedBareLineFeedTerminator",
                 "ParseRequestLine_SignalsRejectedBareLineFeedTerminator", "ParseRequestLine_DoesNotSignalForCrlfTerminator",
                 "ParseHeaders_SignalsAcceptedBareLineFeedTerminator", "ParseHeaders_SignalsRejectedBareLineFeedTerminator",
                 "ParseHeaders_DoesNotSignalForCrlfTerminator", "HttpParser_DefaultsToAcceptingBareLineFeedWhenSwitchNotSet",
                 "HttpParser_RejectsLineFeedTerminatorWhenSwitchSetToTrue",
                 "HttpParser_AcceptsLineFeedTerminatorWhenSwitchSetToFalse"],
         "It checks a counter or a setting for bare LF on one plain line. The other LineFeedTerminator tests of this "
         "file give the same answers for the same kind of line.")
    skip(PARSE, ["ParseRequestLineTlsOverHttp"],
         "The start of a TLS ClientHello. RequestTests.TlsOverHttp sends one to a server.")
    skip(PARSE, ["ParseHeadersCanReadHeaderValueWithoutLeadingWhitespace"],
         "One plain header line, Header:value. The header value tests of this file cover it.")

    first, _, end = source.method("StartOfPathNotFound")
    if 'var requestLine = $"GET \\n";' not in source.text[slice(*source.span(first, end))]:
        raise SystemExit("StartOfPathNotFound changed")
    parser_case(source, "StartOfPathNotFound", label("GET \n"), "GET \nHost: localhost\r\n\r\n", "request-line", True,
                "No target. The parser throws, although it is set to accept a bare LF.",
                "Host: localhost and an empty line added")

    prefix = "GET / HTTP/1.1\r\nHost: localhost\r\n"
    how = "GET / HTTP/1.1 and Host: localhost put in front"
    for test, rejected, note, switch in (
            ("ParseHeadersCanParseEmptyHeaderValues", False, "Header fields with empty values. The parser accepts them.", None),
            ("ParseHeadersCantParseSingleLineFeedWihtoutLineFeedTerminatorEnabled", True,
             "A header line or the head ends in a bare LF. " + STRICT_LF + " The parser throws.",
             "DisableHttp1LineFeedTerminators=true"),
            ("ParseHeadersCanParseSingleLineFeedWithLineFeedTerminatorEnabled", False,
             "A header line ends in a bare LF. With disableHttp1LineFeedTerminators: false, which is Kestrel's "
             "own default, the parser accepts it.", None),
            ("ParseHeadersCantEndWithLineFeedTerminator", True,
             "The head ends in a bare LF. " + STRICT_LF + " The parser throws.", "DisableHttp1LineFeedTerminators=true"),
            ("ParseHeadersCanEndAfterLineFeedTerminator", False,
             "The head ends in a bare LF. With disableHttp1LineFeedTerminators: false, which is Kestrel's own "
             "default, the parser accepts it.", None)):
        first, decl, _ = source.method(test)
        for _, values in source.inline_data(first, decl):
            parser_case(source, test, label(values[0]), prefix + values[0], "headers", rejected, note, how,
                        what="header lines", more={"switches": [switch]} if switch else None)
    for test, note in (
            ("ParseHeadersDoesNotIncludeLeadingWhitespaceInHeaderValue", "Spaces and tabs before a header value. The parser accepts the line and drops them."),
            ("ParseHeadersDoesNotIncludeTrailingWhitespaceInHeaderValue", "Spaces and tabs after a header value. The parser accepts the line and drops them."),
            ("ParseHeadersPreservesWhitespaceWithinHeaderValue", "Spaces and tabs inside a header value. The parser accepts the line and keeps them.")):
        first, decl, _ = source.method(test)
        _, helper, helper_end = source.method("ParseHeadersCanReadHeaderValueWithoutLeadingWhitespace")
        if '$"{headerName}:{rawHeaderValue}\\r\\n"' not in source.text:
            raise SystemExit("VerifyHeader builds its line differently now")
        for _, values in source.inline_data(first, decl):
            parser_case(source, test, label(values[0]), f"{prefix}Header:{values[0]}\r\n\r\n", "headers", False, note,
                        "the test's helper writes Header:<value> CRLF. " + how + " and an empty line added",
                        what="header line")

    for row in data_strings("RequestHeaderInvalidDataLineFeedTerminator", first_per_line=True):
        nameless = row.startswith(":")
        parser_case(source, "ParseHeadersThrowsOnInvalidRequestHeadersLineFeedTerminator", label(row), prefix + row,
                    "headers", True, ("An empty field name on a line that ends in a bare LF. " if nameless else
                                      "A header line that ends in a bare LF. " + STRICT_LF + " ") + "The parser throws. "
                    + data_note(data, "RequestHeaderInvalidDataLineFeedTerminator"), how, what="header lines",
                    more=None if nameless else {"switches": ["DisableHttp1LineFeedTerminators=true"]})

    # Two header values given as byte arrays, written after "Header: " and before CRLF CRLF.
    for test, rejected, note in (
            ("TakeMessageHeadersSucceedsWhenHeaderValueContainsUTF8", False,
             "A header value with two bytes above 0x7F that are valid UTF-8. Kestrel accepts it."),
            ("TakeMessageHeadersThrowsWhenHeaderValueContainsExtendedASCII", True,
             "A header value with the byte 0xE7, which is not valid UTF-8. Kestrel throws.")):
        first, decl, end = conn.method(test)
        text = conn.text[slice(*conn.span(decl, end))]
        value = bytes(int(part, 16) for part in
                      re.search(r"headerValueBytes = new byte\[\] \{ ([^}]*) \}", text).group(1).split(", "))
        if 'headerName = "Header"' not in text or '$"{headerName}: "' not in text or 'GetBytes("\\r\\n\\r\\n")' not in text:
            raise SystemExit(f"{test} changed")
        line = "Header: " + value.decode("iso-8859-1") + "\r\n\r\n"
        parser_case(conn, test, label(line), prefix + line, "headers", rejected, note, how, what="header lines")

    for row in data_strings("RequestLineDotSegmentData", first_per_line=True):
        target = row.split(" ")[1]
        host = authority(target) if "://" in target else ("www.example.com" if row.startswith("CONNECT") else "localhost")
        parser_case(conn, "TakeStartLineRemovesDotSegmentsFromTarget", label(row), f"{row}Host: {host}\r\n\r\n",
                    "request-line", False,
                    "Kestrel accepts the line and removes the dot segments from the path it gives the handler. "
                    + data_note(data, "RequestLineDotSegmentData"), f"Host: {host} and an empty line added")
    lo, hi = data.member("TargetInvalidData")
    pairs = [tuple(evaluate(arg) for arg in args) for _, _, args in data.calls(lo, hi, r"\bdata\.Add\(")]
    if len(pairs) != 21 or '$"{method} {target} HTTP/1.1\\r\\n"' not in conn.text:
        raise SystemExit("TargetInvalidData changed")
    for method, target in pairs:
        line = f"{method} {target} HTTP/1.1\r\n"
        parser_case(conn, "TakeStartLineThrowsWhenRequestTargetIsInvalid", label(line), f"{line}Host: localhost\r\n\r\n",
                    "request-line", True, "Kestrel refuses this request target. " + data_note(data, "TargetInvalidData"),
                    "Host: localhost and an empty line added")
    lo, hi = data.member("MethodNotAllowedRequestLine")
    built = data.text[slice(*data.span(lo, hi))]
    methods = re.findall(r'^\s+"([A-Z]+)",$', built, re.M)
    if (len(methods) != 10 or 'data.Add($"{method} * HTTP/1.1\\r\\n", (int)HttpMethod.Options);' not in built or
            'data.Add($"{method} www.example.com:80 HTTP/1.1\\r\\n", (int)HttpMethod.Connect);' not in built):
        raise SystemExit("MethodNotAllowedRequestLine changed")
    lines = [(f"{method} * HTTP/1.1\r\n", "OPTIONS", "localhost") for method in methods if method != "OPTIONS"]
    lines += [(f"{method} www.example.com:80 HTTP/1.1\r\n", "CONNECT", "www.example.com:80")
              for method in methods if method != "CONNECT"]
    for line, allowed, host in lines:
        first, _, end = conn.method("TakeStartLineThrowsWhenMethodNotAllowed")
        add(f"Http1ConnectionTests.TakeStartLineThrowsWhenMethodNotAllowed({label(line)})", conn, first, end,
            "request-line", f"{line}Host: {host}\r\n\r\n",
            {"level": "parser", "status": 405, "allow": allowed,
             "note": f"This target form is only for {allowed}. Kestrel throws with status 405 and Allow: {allowed}. "
                     "The test reads the status from the exception, not from a reply. "
                     + data_note(data, "MethodNotAllowedRequestLine")},
            adapted=HEAD.format(what="request line", how=f"Host: {host} and an empty line added"), host_subject=True)
    skip(CONN, ["TakeStartLineThrowsOnEncodedNullCharInTarget", "TakeStartLineThrowsOnNullCharInTarget",
                "TakeStartLineThrowsOnNullCharInMethod", "TakeStartLineThrowsOnNullCharInQueryString",
                "ExceptionDetailNotIncludedWhenLogLevelInformationNotEnabled"],
         "The rows of BadHttpRequestTests.TestInvalidRequestLines hold the same faults, and a server answers them.")
    skip(CONN, ["TakeStartLineSetsHttpProtocolProperties"],
         "The same rows as HttpParserTests.ParsesRequestLine, which is sampled.")
    skip(CONN, ["TakeStartLineThrowsWhenTooLong", "MaxRequestHeadersTotalSizeDoesNotThrowForMaxValue",
                "TakeMessageHeadersThrowsWhenHeadersExceedTotalSizeLimit",
                "TakeMessageHeadersThrowsWhenHeadersExceedCountLimit",
                "TakeMessageHeadersDoesNotCountAlreadyConsumedBytesTowardsSizeLimit", "AcceptsHeadersAcrossSends",
                "KeepsSameHeaderCollectionAcrossSends", "ThrowsWhenMaxRequestBodySizeIsSetAfterReadingFromRequestBody",
                "ThrowsWhenMaxRequestBodySizeIsSetToANegativeValue", "ResetResetsHeaderLimits"],
         "The test sets a Kestrel limit to fit its own input, or checks how a limit is set. Our servers have other limits.")
    skip(CONN, ["Http10HostHeaderNotRequired", "Http10HostHeaderAllowed", "Http11EmptyHostHeaderAccepted",
                "Http11ValidHostHeadersAccepted", "BadRequestFor10BadHostHeaderFormat", "BadRequestFor11BadHostHeaderFormat"],
         "It sets a Host value on an object and calls one check. No bytes are given. The functional tests send "
         "the same values: no Host on HTTP/1.0, an empty Host, a host with a port and a=b.")
    skip(CONN, ["ContentLengthShouldBeRemovedWhenBothTransferEncodingAndContentLengthRequestHeadersExist",
                "ContentLengthShouldBeRemovedWhenBothTransferEncodingAndContentLengthAndXContentLengthRequestHeadersExist"],
         "It sets both fields on an object and checks that Content-Length is renamed for the handler. "
         "ChunkedRequestTests sends both fields to a server.")
    skip(CONN, ["ConsumesRequestWhenApplicationDoesNotConsumeIt"], "The body is a mock object. No reply is read.")
    listed = {entry["test"] for entry in skipped} | {case["name"].split("(")[0] for case in cases}
    rest = [name for name, *_ in tests_in(conn) if f"Http1ConnectionTests.{name}" not in listed]
    if len(rest) != 32:
        raise SystemExit(f"Http1ConnectionTests has {len(rest)} tests that no list here names, not 32")
    skip(CONN, rest, "It tests the response API, a reset of the connection object, timers or tokens, not a request.")


MESSAGE = "Core/test/MessageBodyTests.cs"
WRAP_BODY = ("Kestrel's test gives its chunked body reader only the body. Here it follows POST /echo HTTP/1.1, "
             "Host: localhost and Transfer-Encoding: chunked")


def message_body_tests():
    """Chunked bodies the unit tests write to a mock connection with input.Add(...)."""
    source = src(MESSAGE)
    prefix = "POST /echo HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked\r\n\r\n"
    for test, rejected, expected, note in (
            ("BadChunkPrefixThrowsBadRequestException", True, "gg", "A chunk size that is not hex."),
            ("WritingChunkOverMaxChunkSizeThrowsBadRequest", True, "012345678910",
             "Twelve digits and no line end. Kestrel reads at most eight digits of a chunk size."),
            ("InvalidChunkSuffixThrowsBadRequest", True, "1\r\nh0\r\n\rn", "No CRLF after the chunk data."),
            ("ReadThrowsGivenChunkPrefixGreaterThanMaxInt", True, "80000000\r\n",
             "A chunk size of 2 GiB. Kestrel refuses a size over the largest 32-bit integer."),
            ("ReadThrowsGivenChunkPrefixGreaterThan8Bytes", True, "012345678\r",
             "A chunk size of nine digits. Kestrel reads at most eight."),
            ("CanReadChunkSizeWithMaximumNumberOfHexDigits", False, "0000000A\r\naaaaaaaaaa\r\n0\r\n\r\n",
             "A chunk size of eight digits with leading zeros. The reader accepts it.")):
        first, decl, end = source.method(test)
        text = source.text[slice(*source.span(decl, end))]
        thrown = "ThrowsAsync<" in text
        env = {"i.ToString(CultureInfo.InvariantCulture)": "".join(str(i) for i in range(11)),
               "chunkSizePrefix": "0000000A", "data": "a" * 10}
        body_text = "".join(evaluate(args[0], env) for _, _, args in source.calls(decl, end, r"\binput\.Add\("))
        if thrown != rejected or body_text != expected:
            raise SystemExit(f"{test} changed: {body_text!r}")
        add(f"MessageBodyTests.{test}", source, first, end, "framing", prefix + body_text,
            {"level": "parser", "rejected": rejected, "inferred": ["rejected"],
             "note": note + (" The reader throws. " if rejected else " ") +
             "This test calls Kestrel's body reader, not a server, and shows no reply."},
            adapted=WRAP_BODY, host_subject=True)
    taken = {case["name"] for case in cases}
    skip(MESSAGE, ["ReadExitsGivenIncompleteChunkedExtension", "ReadExitsGivenIncompleteChunkedExtensionValue",
                   "ReadExitsGivenIncompleteChunkedExtensionQuotedStringValue",
                   "ReadExitsGivenIncompleteChunkedExtensionQuotedStringValueSplitAtBoundary"],
         "A chunk extension that reaches the reader in two pieces. ChunkedRequestTests.AllowsValidChunkExtensions "
         "sends the same forms to a server.")
    skip(MESSAGE, ["ForThrowsWhenFinalTransferCodingIsNotChunked", "ForThrowsWhenMethodRequiresLengthButNoContentLengthSetHttp10",
                   "ForReturnsZeroLengthWhenNoContentLengthOrTransferEncodingIsSetHttp11"],
         "It sets header fields on an object, with no bytes. The functional tests send the same fields to a server.")
    listed = {entry["test"] for entry in skipped} | taken
    skip(MESSAGE, [name for name, *_ in tests_in(source) if f"MessageBodyTests.{name}" not in listed],
         "It tests how a handler reads, cancels or drains a plain body on a mock connection, not what is accepted.")


def other_files():
    folder = "test/InMemory.FunctionalTests"
    for name, why in (
            ("MaxRequestLineSizeTests", "The test sets MaxRequestLineSize to fit its own request line."),
            ("RequestHeaderLimitsTests", "The test sets Kestrel's header count or size limit to fit its own input."),
            ("MaxRequestBodySizeTests", "The test sets MaxRequestBodySize, globally or from the handler."),
            ("KeepAliveTimeoutTests", "The test advances a fake clock between writes. The runner sends one write."),
            ("RequestHeadersTimeoutTests", "The test advances a fake clock between writes. The runner sends one write."),
            ("RequestBodyTimeoutTests", "The test advances a fake clock between writes. The runner sends one write."),
            ("UpgradeTests", "The handler upgrades the connection. Our example does not.")):
        skip(f"{folder}/{name}.cs", None, why)
    taken = {Path(path).name for path in (BAD, CHUNKED, REQUEST, TARGET)}
    named = {entry["test"].split(".")[0] + ".cs" for entry in skipped}
    about = {"CertificateLoaderTests.cs": "TLS certificates", "ChunkedResponseTests.cs": "chunked responses",
             "ConnectionLimitTests.cs": "a limit on open connections", "ConnectionMiddlewareTests.cs": "connection middleware",
             "DefaultHeaderTests.cs": "response fields", "EventSourceTests.cs": "event tracing",
             "HttpConnectionManagerTests.cs": "a warning for a starved thread pool",
             "HttpProtocolSelectionTests.cs": "the choice between HTTP versions",
             "HttpsConnectionMiddlewareTests.cs": "TLS", "HttpsTests.cs": "TLS", "KestrelMetricsTests.cs": "metrics",
             "LoggingConnectionMiddlewareTests.cs": "logging", "ResponseDrainingTests.cs": "a client that reads slowly",
             "ResponseHeaderTests.cs": "response fields", "ResponseTests.cs": "responses",
             "TlsListenerTests.cs": "TLS"}
    files = {path.name for path in (TREE / KESTREL / folder).glob("*.cs")} - taken - named
    if files != set(about):
        raise SystemExit(f"{folder} holds other files now: {sorted(files ^ set(about))}")
    for name in sorted(files):
        skip_file(f"{folder}/{name}", f"The file tests {about[name]}, not which requests are accepted.")
    skip_file("Core/test/StartLineTests.cs", "It parses plain request lines and checks which strings are "
              "reused for the next request. No reply is read.")
    skip_file("Core/test/HttpRequestHeadersTests.cs", "It tests the header collection object, with no bytes on a wire.")


def finish():
    out = []
    for case in cases:
        data = case.pop("_bytes")
        host = case.pop("_host")
        out.append(case)
        changed = data
        if host == "empty":
            changed = re.sub(rb"(?<=\r\n)Host:[ \t]*(?=\r\n)", b"Host: localhost", data)
            why = HOST_EMPTY
        elif host == "add" and b"\r\n\r\n" in data and data[16:17] not in (b" ", b"\t"):
            # A whole head with no Host. A line that starts with a space would fold into the Host line.
            if not data.startswith(b"GET / HTTP/1.1\r\n") or re.search(rb"(?i)\r\nhost[ \t]*:", data):
                raise SystemExit(f"{case['name']}: not the shape the Host copy expects")
            changed = data[:16] + b"Host: localhost\r\n" + data[16:]
            why = HOST_ADDED
        elif host == "complete":
            if data.count(b"\r\n") != 1 or not data.endswith(b"\r\n"):
                raise SystemExit(f"{case['name']}: not a lone request line")
            changed = data + b"Host: localhost\r\n\r\n"
            why = COMPLETED
        if changed == data:
            continue
        suffix = " [adapted: head completed]" if host == "complete" else " [adapted: Host]"
        copy = {"name": case["name"] + suffix, "source": case["source"], "kind": case["kind"], **body(changed)}
        for key in ("closeWrite", "continueBody"):
            if key in case:
                copy[key] = case[key]
        copy["adapted"] = (case["adapted"] + ". Also: " + why) if "adapted" in case else why
        copy["kestrel"] = case["kestrel"]
        out.append(copy)
    names = [case["name"] for case in out]
    doubles = sorted({name for name in names if names.count(name) > 1})
    if doubles:
        raise SystemExit(f"duplicate names: {doubles[:5]}")
    save("cases.json", json.dumps(out, indent=1, ensure_ascii=True))
    save("skipped.json", json.dumps(skipped, indent=1))
    adapted = sum("adapted" in case for case in out)
    print(f"{len(out)} cases: {len(out) - adapted} with the test's own bytes, {adapted} adapted, "
          f"{len(skipped)} skip entries")


if __name__ == "__main__":
    bad_http_request_tests()
    chunked_request_tests()
    request_tests()
    parser_tests()
    message_body_tests()
    other_files()
    check_every_test()
    finish()
