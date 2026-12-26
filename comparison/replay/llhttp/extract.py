"""Rebuild cases.json from llhttp's own request tests at the pinned commit.

llhttp is the parser inside Node's HTTP server. Its tests are Markdown files:
each test is a heading, a fenced `http` block with the raw input and a fenced
`log` block with the parser events the test expects. This script reads every
test in test/request/*.md, turns the input into bytes the way llhttp's own
test runner does (test/md-test.ts) and reads accept or reject from the log.

    python comparison/replay/llhttp/extract.py [--check] [path-to-llhttp-tree]

The default tree is comparison/sources/llhttp. This script reads files only.
Every `span` line of every log is checked against the decoded bytes, so a
mistake in the decoding stops the build instead of changing a case.
"""
import base64
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PIN = next(line.split()[2] for line in (ROOT / "evidence/sources.lock").read_text().splitlines()
           if line.startswith("nodejs/llhttp "))
ARGS = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
CHECK = "--check" in sys.argv[1:]
TREE = Path(ARGS[0]) if ARGS else ROOT / "comparison/sources/llhttp"
TESTS = TREE / "test/request"
RUNNER = f"https://github.com/nodejs/llhttp/blob/{PIN}/test/md-test.ts#L153-L176"

# The order test/md-test.ts runs the files in.
FILES = ["sample", "lenient-headers", "lenient-header-value-relaxed", "lenient-version", "method", "uri",
         "connection", "content-length", "transfer-encoding", "invalid", "finish", "pausing", "pipelining"]
# src/llhttp/constants.ts, ERROR.
ERRORS = {2: "STRICT", 3: "LF_EXPECTED", 4: "UNEXPECTED_CONTENT_LENGTH", 5: "CLOSED_CONNECTION",
          6: "INVALID_METHOD", 7: "INVALID_URL", 8: "INVALID_CONSTANT", 9: "INVALID_VERSION",
          10: "INVALID_HEADER_TOKEN", 11: "INVALID_CONTENT_LENGTH", 12: "INVALID_CHUNK_SIZE",
          14: "INVALID_EOF_STATE", 15: "INVALID_TRANSFER_ENCODING", 21: "PAUSED", 22: "PAUSED_UPGRADE",
          23: "PAUSED_H2_UPGRADE", 25: "CR_EXPECTED", 30: "UNEXPECTED_SPACE"}
PAUSES = {21, 22, 23}
KINDS = {"sample": "other", "lenient-headers": "headers", "lenient-header-value-relaxed": "headers",
         "lenient-version": "request-line", "method": "request-line", "uri": "request-line",
         "connection": "persistence", "content-length": "framing", "transfer-encoding": "framing",
         "finish": "framing", "pipelining": "persistence"}
HOST = ("Host: localhost added after the request line of each HTTP/1.1 message that has no Host field. "
        "llhttp does not look at Host, and our servers would refuse for that alone.")
PARSER = ("llhttp is a parser. The test asserts parser events, not a reply. Node answers 400 and closes "
          "when llhttp reports an error, but this test does not show that.")


def save(name, text):
    """Write a file, or with --check only compare it with what is on disk."""
    path = HERE / name
    if not CHECK:
        path.write_text(text + "\n")
    elif not path.exists() or path.read_text() != text + "\n":
        raise SystemExit(f"{path.relative_to(ROOT)} is not what this script builds from the pinned source")


def decode(text):
    """What test/md-test.ts does to the `http` block before it feeds the parser."""
    text = re.sub(r"\n\Z", "", text, count=1)      # Remove trailing newline (one, at the very end)
    text = re.sub(r"\\(\r\n|\r|\n)", "", text)      # Remove escaped newlines
    text = re.sub(r"\r\n|\r|\n", "\r\n", text)      # Normalize all newlines
    text = text.replace("\\r", "\r").replace("\\n", "\n").replace("\\t", "\t").replace("\\f", "\f")
    text = re.sub(r"\\x([0-9a-fA-F]+)", lambda m: chr(int(m.group(1), 16)), text)
    text = re.sub(r"\\([0-7]{1,3})", lambda m: chr(int(m.group(1), 8)), text)
    if "${" in text:
        raise SystemExit("inline JavaScript in a request test. This script does not evaluate it.")
    # The fixture hands the string to the parser as UTF-8. The span check below confirms it.
    return text.encode("utf-8")


def tests(name):
    """Yield (title, first line, last line, meta, http text, log lines) for each test in a file."""
    lines = (TESTS / f"{name}.md").read_text(encoding="utf-8").split("\n")
    title = start = meta = http = None
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("#"):
            title, start, meta, http = line.lstrip("#").strip(), index + 1, None, None
        elif line.startswith("<!-- meta="):
            meta = json.loads(line[len("<!-- meta="):line.rindex("-->")])
        elif line.startswith("```"):
            fence = line[3:].strip()
            end = next(n for n in range(index + 1, len(lines)) if lines[n].startswith("```"))
            block = lines[index + 1:end]
            if fence == "http":
                http = "\n".join(block) + "\n"
            elif fence == "log" and http is not None:
                if meta is None:
                    raise SystemExit(f"{name}.md:{start}: no meta line")
                yield title, start, end + 1, meta, http, block
                http = None
            index = end
        index += 1


def unescape(value):
    """Undo the escapes the fixture prints in a span value."""
    return (value.replace("\\r", "\r").replace("\\n", "\n").replace("\\t", "\t").replace("\\f", "\f")
            .encode("utf-8"))


def read_log(where, data, log):
    """Check the spans against the bytes and collect what the parser decided."""
    seen = {"begins": [], "versions": [], "completes": 0, "error": None, "finish": None, "fields": []}
    for line in log:
        if line.startswith("/"):
            continue  # A regular expression line. None of them carries a span we need.
        span = re.fullmatch(r'off=(\d+) len=(\d+) span\[(\w+)\]="(.*)"', line)
        if span:
            off, length, what, value = int(span.group(1)), int(span.group(2)), span.group(3), span.group(4)
            if off + length > len(data):
                raise SystemExit(f"{where}: span {what} at {off} runs past the {len(data)} bytes decoded")
            if data[off:off + length] != unescape(value):
                raise SystemExit(f"{where}: span {what} at {off} is {data[off:off + length]!r}, "
                                 f"the log says {value!r}")
            if what == "version":
                seen["versions"].append((off + length, value))
            if what == "header_field":
                seen["fields"].append((off, value.lower()))
            continue
        event = re.fullmatch(r"off=(\d+|NULL) (.*)", line)
        if not event:
            raise SystemExit(f"{where}: cannot read log line {line!r}")
        off, text = event.groups()
        if off != "NULL" and int(off) > len(data):
            raise SystemExit(f"{where}: the log has an event at {off}, past the {len(data)} bytes decoded")
        if text == "message begin":
            seen["begins"].append(int(off))
        elif text == "message complete":
            if seen["error"] is None:
                seen["completes"] += 1
        elif text.startswith("error code="):
            code, reason = re.fullmatch(r'error code=(\d+) reason="(.*)"', text).groups()
            if seen["error"] is None:
                seen["error"] = (int(code), reason, int(off))
        elif text.startswith("finish="):
            seen["finish"] = int(text[len("finish="):])
    return seen


def add_host(data, seen):
    """Insert a Host field after the request line of each HTTP/1.1 message without one.

    Returns None when nothing needs adding, or when a request line does not end
    in CRLF. Such a test is about the line ending, and that comes before Host.
    """
    out = bytearray()
    last = 0
    changed = False
    bounds = seen["begins"] + [len(data)]
    for index, begin in enumerate(seen["begins"]):
        end = bounds[index + 1]
        version = next(((off, value) for off, value in seen["versions"] if begin <= off <= end), None)
        if version is None or version[1] != "1.1":
            continue
        if re.search(rb"(?i)\nhost[ \t]*:", data[begin:end]):
            continue
        if data[version[0]:version[0] + 2] != b"\r\n":
            return None
        cut = version[0] + 2
        out += data[last:cut] + b"Host: localhost\r\n"
        last = cut
        changed = True
    out += data[last:]
    return bytes(out) if changed else None


def body(data):
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        return {"requestBase64": base64.b64encode(data).decode()}
    return {"request": text}


def main():
    cases = []
    skipped = []
    for name in FILES:
        for title, first, last, meta, http, log in tests(name):
            where = f"{name}.md:{first}"
            source = f"https://github.com/nodejs/llhttp/blob/{PIN}/test/request/{name}.md#L{first}-L{last}"
            test = f"{name}.md: {title}"
            if meta.get("pause"):
                skipped.append({"test": test, "source": source, "cases": 1,
                                "why": f"The test harness pauses the parser in {meta['pause']}. "
                                       "The log stops there, so it shows neither accept nor reject."})
                continue
            if meta.get("skipBody"):
                skipped.append({"test": test, "source": source, "cases": 1,
                                "why": "The test harness tells the parser to skip the body, as a client does "
                                       "for a reply to HEAD. A server never does that for a request."})
                continue
            data = decode(http)
            seen = read_log(where, data, log)
            mode = meta["type"]
            if not (mode == "request" or mode.startswith("request-")):
                raise SystemExit(f"{where}: unexpected type {mode}")
            mode = "strict" if mode in ("request", "request-finish") else mode[len("request-"):]
            expect = {"level": "parser", "mode": mode, "messages": seen["completes"]}
            error = seen["error"]
            finish = seen["finish"]
            close_write = finish is not None
            notes = []
            if error and error[0] not in PAUSES:
                expect["error"] = {"code": error[0], "name": "HPE_" + ERRORS[error[0]], "reason": error[1],
                                   "offset": error[2]}
                expect["rejected"] = seen["completes"] == 0
                if seen["completes"]:
                    notes.append(f"llhttp completes {seen['completes']} message(s), then reports error "
                                 f"{error[0]} (HPE_{ERRORS[error[0]]}, \"{error[1]}\") at offset {error[2]}. "
                                 "The first request is accepted.")
                else:
                    notes.append(f"llhttp reports error {error[0]} (HPE_{ERRORS[error[0]]}, \"{error[1]}\") "
                                 f"at offset {error[2]}, before any message completes.")
            elif error:
                expect["paused"] = {"code": error[0], "name": "HPE_" + ERRORS[error[0]], "reason": error[1],
                                    "offset": error[2]}
                if error[0] == 22:
                    expect["rejected"] = False
                    notes.append(f"llhttp reads the head and pauses at offset {error[2]} for the caller to take "
                                 "the connection (CONNECT or Upgrade). It does not report a fault. What follows "
                                 "is not parsed as HTTP.")
                else:
                    notes.append(f"llhttp pauses at offset {error[2]} with HPE_{ERRORS[error[0]]} "
                                 f"(\"{error[1]}\"). The test shows neither accept nor reject.")
            elif finish is not None:
                expect["finish"] = finish
                if finish == 0:
                    expect["rejected"] = False
                    notes.append(f"llhttp completes {seen['completes']} message(s). llhttp_finish() then returns "
                                 "0: the input may end here.")
                else:
                    expect["rejected"] = seen["completes"] == 0
                    notes.append(f"The input ends inside a message. llhttp_finish() returns {finish} "
                                 "(HPE_INVALID_EOF_STATE): the end of input is an error here.")
            elif seen["completes"]:
                expect["rejected"] = False
                expect["served"] = seen["completes"]
                expect["refused"] = 0
                expect["inferred"] = ["served", "refused"]
                notes.append(f"llhttp parses {seen['completes']} complete message(s) and reports no error.")
            else:
                notes.append("The log ends with no error and no complete message: the input stops inside "
                             "a message. Nothing here is comparable.")
            if mode != "strict":
                notes.append(f"The test turns on llhttp's {mode} leniency. Without it llhttp is stricter. "
                             "Node turns leniency on only with --insecure-http-parser or the "
                             "insecureHTTPParser option.")
            notes.append(PARSER)
            kind = KINDS.get(name)
            if kind is None:  # invalid.md mixes all kinds
                reason = (error[1] if error else "").lower()
                kind = ("headers" if "header" in reason else
                        "framing" if "chunk" in reason or "content-length" in reason or "transfer" in reason
                        else "request-line")
            extra = {"closeWrite": True} if close_write else {}
            with_host = add_host(data, seen)
            original = dict(expect)
            if with_host is not None:
                # Our servers answer 400 to an HTTP/1.1 request without Host. On the bytes as
                # llhttp's test has them, an accept cannot be compared and a refusal says little.
                if original.get("rejected") is False:
                    del original["rejected"]
                    original.pop("served", None)
                    original.pop("refused", None)
                    original.pop("inferred", None)
                    original["note"] = " ".join(notes + [
                        "The input has an HTTP/1.1 request with no Host field, which our servers refuse. "
                        "Nothing here is comparable. See the copy with Host added."])
                else:
                    original["note"] = " ".join(notes + [
                        "The input has no Host field, so a refusal by our servers may be for that. "
                        "See the copy with Host added."])
            else:
                original["note"] = " ".join(notes)
            cases.append({"name": test, "source": source, "kind": kind, **body(data), **extra,
                          "llhttp": original})
            if with_host is not None:
                adapted = dict(expect)
                adapted["note"] = " ".join(notes)
                cases.append({"name": f"{test} [adapted: Host]", "source": source, "kind": kind,
                              **body(with_host), **extra, "adapted": HOST, "llhttp": adapted})
    for path, why in (
            ("response", "Responses, read as a client would."),
            ("url.md", "Input for the URL parser alone. It holds no request."),
            ("header-value-relaxed-test.ts", "A C program that puts each byte value in a header value and splits the "
             "input. lenient-header-value-relaxed.md and sample.md hold examples of the same rule."),
            ("headers-test.ts", "The generated C header file. It holds no input."),
            ("dispatch/dispatch_test.c", "One plain request with five fields, parsed whole and byte by byte to compare two "
             "compiled scanners."),
            ("fuzzers/fuzz_parser.c", "A fuzz target. It holds no input.")):
        if not (TREE / "test" / path).exists():
            raise SystemExit(f"test/{path} is gone")
        kind = "tree" if (TREE / "test" / path).is_dir() else "blob"
        skipped.append({"test": f"test/{path}", "source": f"https://github.com/nodejs/llhttp/{kind}/{PIN}/test/{path}",
                        "cases": 0, "why": why})
    names = [case["name"] for case in cases]
    for name in sorted({name for name in names if names.count(name) > 1}):
        # A file may use one heading twice. Tell them apart by line, as llhttp's runner does.
        for case in cases:
            if case["name"] == name:
                line = re.search(r"#L(\d+)", case["source"]).group(1)
                base, _, tail = name.partition(" [adapted")
                case["name"] = f"{base} (line {line})" + (" [adapted" + tail if tail else "")
    save("cases.json", json.dumps(cases, indent=1, ensure_ascii=True))
    save("skipped.json", json.dumps(skipped, indent=1))
    originals = [case for case in cases if "adapted" not in case]
    print(f"{len(cases)} cases: {len(originals)} from llhttp's tests, {len(cases) - len(originals)} adapted copies, "
          f"{len(skipped)} skip entries")


if __name__ == "__main__":
    main()
