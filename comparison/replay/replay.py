"""Replay wire cases from another server's tests against one of our servers.

    python comparison/replay/replay.py --server csharp comparison/replay/go/cases.json
    python comparison/replay/replay.py --cmd "./my-server {port}" --port 18123 CASES
    python comparison/replay/replay.py --self-test comparison/replay/go/cases.json

Each case is sent on a fresh loopback connection. The runner records the
status lines, whether the server closed and how many replies came back, then
compares them with what the upstream test asserts. --self-test checks case
files and the runner's own parsing. It starts no server and opens no port.
See README.md in this directory for the case schema.
"""
import argparse
import base64
import contextlib
import datetime
import json
import os
from pathlib import Path
import re
import select
import shlex
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

KINDS = {"framing", "request-line", "headers", "host", "expect", "persistence", "limits", "other"}
CASE_KEYS = {"name", "source", "kind", "request", "requestBase64", "requestParts", "closeWrite",
             "continueBody", "continueBodyBase64", "adapted"}
PERMALINK = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/blob/([0-9a-f]{40})/(\S+?)#L(\d+)(?:-L(\d+))?")
STATUS_LINE = re.compile(rb"(HTTP/\d\.\d) (\d{3})(?: [^\r\n]*)?\r?\n")
# A first reply with one of these codes, or no reply, counts as the server
# refusing the request. 404 and 405 do not: the request was parsed and routed.
REJECTIONS = {400, 408, 411, 413, 414, 417, 421, 431, 501, 505}
FIELDS = {
    "status": int, "statusFrom": str, "rejected": bool, "closes": bool, "served": int, "refused": int, "interim": list,
    "connection": list, "version": str, "bodyError": bool, "inferred": list, "level": str, "note": str,
}


# --- case files -----------------------------------------------------------------

def request_bytes(case):
    """The exact bytes to send for a case."""
    if "request" in case:
        return case["request"].encode("utf-8")
    if "requestBase64" in case:
        return base64.b64decode(case["requestBase64"], validate=True)
    out = bytearray()
    for part in case["requestParts"]:
        if "text" in part:
            out += part["text"].encode("utf-8")
        elif "base64" in part:
            out += base64.b64decode(part["base64"], validate=True)
        else:
            out += part["repeat"].encode("utf-8") * part["count"]
    return bytes(out)


def continue_bytes(case):
    if "continueBody" in case:
        return case["continueBody"].encode("utf-8")
    if "continueBodyBase64" in case:
        return base64.b64decode(case["continueBodyBase64"], validate=True)
    return b""


def load(path):
    data = json.loads(Path(path).read_text())
    return data["cases"] if isinstance(data, dict) else data


def upstream_key(path, cases, wanted=None):
    """The name of the object that holds the upstream expectation, such as 'go'."""
    if wanted:
        return wanted
    folder = Path(path).resolve().parent.name
    if cases and all(isinstance(case, dict) and isinstance(case.get(folder), dict) for case in cases):
        return folder
    keys = {key for case in cases if isinstance(case, dict)
            for key, value in case.items() if isinstance(value, dict) and "note" in value}
    if len(keys) != 1:
        raise SystemExit(f"{path}: cannot tell which key holds the upstream expectation. Pass --upstream.")
    return keys.pop()


def pins():
    return {line.split()[0]: line.split()[-1]
            for line in (ROOT / "evidence/sources.lock").read_text().splitlines() if line.strip()}


def validate(path, wanted=None):
    """Return (problems, summary) for one case file. Reads files only."""
    problems = []
    notes = []
    try:
        cases = load(path)
    except (OSError, ValueError) as error:
        return [f"cannot read: {error}"], ""
    if not isinstance(cases, list) or not cases:
        return ["the file must hold a non-empty list of cases"], ""
    try:
        key = upstream_key(path, cases, wanted)
    except SystemExit as error:
        return [str(error)], ""
    pinned = pins()
    seen = set()
    kinds = {}
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            problems.append(f"case {index}: not an object")
            continue
        name = case.get("name")
        where = f"case {index} ({name!r})"

        def bad(text):
            problems.append(f"{where}: {text}")
        if not isinstance(name, str) or not name.strip():
            bad("name must be a non-empty string")
        elif name in seen:
            bad("duplicate name")
        seen.add(name)
        if case.get("kind") not in KINDS:
            bad(f"kind must be one of {sorted(KINDS)}")
        kinds[case.get("kind")] = kinds.get(case.get("kind"), 0) + 1
        for extra in sorted(set(case) - CASE_KEYS - {key}):
            notes.append(f"{where}: key {extra!r} is not used by the runner")
        link = PERMALINK.fullmatch(case.get("source") or "")
        if not link:
            bad("source must be a GitHub permalink to a file with a line anchor (#L10 or #L10-L20)")
        else:
            repo, commit, _, first, last = link.groups()
            if repo not in pinned:
                bad(f"source repository {repo} is not in evidence/sources.lock")
            elif commit != pinned[repo]:
                bad(f"source commit {commit} is not the pin {pinned[repo]}")
            if last and int(last) < int(first):
                bad("source line range runs backwards")
        forms = [form for form in ("request", "requestBase64", "requestParts") if form in case]
        if len(forms) != 1:
            bad("needs exactly one of request, requestBase64 and requestParts")
        else:
            try:
                if forms == ["request"] and not isinstance(case["request"], str):
                    raise ValueError("request must be a string")
                if not request_bytes(case):
                    raise ValueError("no bytes to send")
                continue_bytes(case)
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                bad(f"request does not decode: {error}")
        if not isinstance(case.get("closeWrite", False), bool):
            bad("closeWrite must be true or false")
        if "adapted" in case and not (isinstance(case["adapted"], str) and case["adapted"].strip()):
            bad("adapted must say what was changed")
        expect = case.get(key)
        if not isinstance(expect, dict):
            bad(f"missing the {key!r} object")
            continue
        if not isinstance(expect.get("note"), str) or not expect["note"].strip():
            bad(f"{key}.note must be one sentence or more")
        for field, value in expect.items():
            kind = FIELDS.get(field)
            if kind is None:
                continue  # Another suite may record more. Unknown fields are not compared.
            if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
                bad(f"{key}.{field} must be {kind.__name__}")
        status = expect.get("status")
        if isinstance(status, int) and not 100 <= status <= 599:
            bad(f"{key}.status is not a status code")
        if isinstance(expect.get("served"), int) and expect["served"] < 0:
            bad(f"{key}.served is negative")
        if isinstance(expect.get("refused"), int) and not 0 <= expect["refused"] <= expect.get("served", expect["refused"]):
            bad(f"{key}.refused must be between 0 and served")
        if expect.get("statusFrom", "server") not in ("server", "handler"):
            bad(f"{key}.statusFrom must be 'server' or 'handler'")
        if any(not isinstance(code, int) or not 100 <= code <= 199 for code in expect.get("interim") or []):
            bad(f"{key}.interim must list 1xx codes")
        for field in expect.get("inferred") or []:
            if field not in expect:
                bad(f"{key}.inferred names {field!r}, which is not recorded")
    summary = f"{len(cases)} cases, upstream key {key!r}: " + ", ".join(
        f"{kind} {count}" for kind, count in sorted(kinds.items(), key=lambda item: str(item[0])))
    return problems, "\n".join(notes + [summary])


# --- reading replies ------------------------------------------------------------

def parse_replies(data, first_is_head=False):
    """Split what the server sent into replies. Returns (replies, leftover bytes)."""
    replies = []
    pos = 0
    while pos < len(data):
        match = STATUS_LINE.match(data, pos)
        if not match:
            break
        end = data.find(b"\r\n\r\n", match.end() - 2)
        if end < 0:
            break
        fields = {}
        for line in data[match.end():end].split(b"\r\n"):
            name, _, value = line.partition(b":")
            fields.setdefault(name.strip().lower().decode("latin-1"), []).append(value.strip().decode("latin-1"))
        code = int(match.group(2))
        reply = {"line": match.group(0).rstrip(b"\r\n").decode("latin-1"),
                 "version": match.group(1).decode(), "status": code,
                 "connection": [token.strip().lower() for value in fields.get("connection", [])
                                for token in value.split(",") if token.strip()],
                 "complete": True}
        pos = end + 4
        head = first_is_head and not any(r["status"] >= 200 for r in replies)
        if code < 200 or code in (204, 304) or head:
            pass
        elif "chunked" in ",".join(fields.get("transfer-encoding", [])).lower():
            while True:
                eol = data.find(b"\r\n", pos)
                try:
                    size = int(data[pos:eol].split(b";")[0], 16) if eol >= 0 else None
                except ValueError:
                    size = None
                if size is None:
                    reply["complete"] = False
                    pos = len(data)
                    break
                if size == 0:
                    # The last chunk, then an optional trailer section, then an empty line.
                    end = data.find(b"\r\n\r\n", eol)
                    reply["complete"] = end >= 0
                    pos = end + 4 if end >= 0 else len(data)
                    break
                pos = eol + 2 + size + 2
                if pos > len(data):
                    reply["complete"] = False
                    pos = len(data)
                    break
        elif "content-length" in fields:
            try:
                length = int(fields["content-length"][0])
            except ValueError:
                length = 0
            reply["complete"] = pos + length <= len(data)
            pos = min(pos + length, len(data))
        else:
            reply["untilClose"] = True
            pos = len(data)
        replies.append(reply)
    return replies, data[pos:]


def observe(data, closed, case, reset=False, error=None):
    """Turn the received bytes into the fields we compare."""
    replies, leftover = parse_replies(data, request_bytes(case).startswith(b"HEAD "))
    final = [reply for reply in replies if reply["status"] >= 200]
    first = final[0] if final else None
    interim = []
    for reply in replies:
        if reply["status"] >= 200:
            break
        interim.append(reply["status"])
    seen = {
        "lines": [reply["line"] for reply in replies],
        "statuses": [reply["status"] for reply in final],
        "status": first["status"] if first else None,
        "version": first["version"] if first else (replies[0]["version"] if replies else None),
        "connection": first["connection"] if first else None,
        "interim": interim,
        "served": len(final),
        "refused": sum(reply["status"] in REJECTIONS for reply in final),
        "closes": closed,
        "reset": reset,
        "bytes": len(data),
        "rejected": first is None or first["status"] in REJECTIONS,
    }
    if any(not reply["complete"] for reply in replies):
        seen["incomplete"] = True
    if leftover:
        seen["leftover"] = leftover[:120].decode("latin-1")
    if error:
        seen["error"] = error
    return seen


def compare(expect, seen, close_write=False):
    """Field by field verdicts, then one verdict for the case."""
    fields = {}

    def put(name, want, got, comparable=True, why=None):
        verdict = "unknown" if not comparable else ("agree" if want == got else "differ")
        fields[name] = {"upstream": want, "ours": got, "verdict": verdict}
        if why:
            fields[name]["why"] = why

    handler = expect.get("statusFrom") == "handler"
    if "status" in expect:
        if handler:
            put("status", expect["status"], seen["status"], False,
                "the upstream status comes from its test handler, so only accept or reject is compared")
        else:
            put("status", expect["status"], seen["status"])
    if "rejected" in expect:
        if expect.get("bodyError"):
            put("rejected", expect["rejected"], seen["rejected"], False, "the upstream handler saw a body error")
        else:
            put("rejected", expect["rejected"], seen["rejected"])
    if "closes" in expect:
        put("closes", expect["closes"], seen["closes"], not close_write,
            "the runner half-closed, so a close by the server says little" if close_write else None)
    if "served" in expect:
        put("served", expect["served"], seen["served"])
    if "refused" in expect:
        put("refused", expect["refused"], seen["refused"])
    if "interim" in expect:
        put("interim", expect["interim"], seen["interim"])
    if "connection" in expect:
        put("connection", sorted(token.lower() for token in expect["connection"]),
            sorted(seen["connection"]) if seen["connection"] is not None else None)
    if "version" in expect:
        put("version", expect["version"], seen["version"])
    verdicts = [field["verdict"] for field in fields.values()]
    if seen.get("error", "").startswith("connect"):
        overall = "unknown"
    elif "differ" in verdicts:
        overall = "differ"
    elif "agree" in verdicts:
        overall = "agree"
    else:
        overall = "unknown"
    return fields, overall


# --- the wire -------------------------------------------------------------------

def exchange(address, data, close_write=False, after_continue=b"", timeout=5.0, idle=1.0):
    """Send the bytes on a new connection. Returns (received, closed, reset, error)."""
    try:
        sock = socket.create_connection(address, timeout=timeout)
    except OSError as error:
        return b"", False, False, f"connect failed: {error}"
    return converse(sock, data, close_write, after_continue, timeout, idle)


def converse(sock, data, close_write=False, after_continue=b"", timeout=5.0, idle=1.0):
    """Send the bytes on a connected socket and read until the peer closes or goes quiet."""
    received = bytearray()
    closed = reset = False
    error = None
    pending = memoryview(data)
    half_closed = False
    with sock:
        sock.setblocking(False)
        last = time.monotonic()
        while True:
            now = time.monotonic()
            # While bytes are still going out, or nothing has come back, allow
            # the full timeout. After a reply, a quiet period ends the case.
            limit = timeout if (len(pending) or not received) else idle
            wait = last + limit - now
            if wait <= 0:
                if len(pending):
                    error = f"server stopped reading with {len(pending)} bytes unsent"
                break
            readable, writable, _ = select.select([sock], [sock] if len(pending) else [], [], wait)
            if writable:
                try:
                    sent = sock.send(pending[:65536])
                    pending = pending[sent:]
                    last = time.monotonic()
                except BlockingIOError:
                    pass
                except OSError as failure:
                    error = f"send failed with {len(pending)} bytes unsent: {failure.__class__.__name__}"
                    pending = pending[:0]
                if not len(pending) and close_write and not half_closed:
                    half_closed = True
                    with contextlib.suppress(OSError):
                        sock.shutdown(socket.SHUT_WR)
            if readable:
                try:
                    chunk = sock.recv(65536)
                except BlockingIOError:
                    continue
                except ConnectionError:
                    closed = reset = True
                    break
                if not chunk:
                    closed = True
                    break
                received += chunk
                last = time.monotonic()
                if after_continue and b"\r\n\r\n" in received and STATUS_LINE.match(received) and \
                        STATUS_LINE.match(received).group(2) == b"100":
                    pending = memoryview(bytes(pending) + after_continue)
                    after_continue = b""
    return bytes(received), closed, reset, error


def named_servers():
    from tests.library.consumers import EXAMPLES
    return {name: (cmd + [str(port)], port) for name, (cmd, port) in EXAMPLES.items()}


def command(args):
    if args.server:
        cmd, port = named_servers()[args.server]
        # The example takes its port as the last argument. --port must reach it.
        if args.port:
            cmd = [*cmd[:-1], str(args.port)]
        return [str(part) for part in cmd], args.port or port, args.label or args.server
    if not args.port:
        raise SystemExit("--cmd needs --port")
    parts = shlex.split(args.cmd)
    if any("{port}" in part for part in parts):
        parts = [part.replace("{port}", str(args.port)) for part in parts]
    else:
        parts.append(str(args.port))
    return parts, args.port, args.label or Path(parts[0]).name


def run(args):
    from tests.interop import server
    args.cases = str(Path(args.cases).resolve())
    os.chdir(ROOT)  # The example server commands are relative to the repository root.
    cases = load(args.cases)
    problems, _ = validate(args.cases, args.upstream)
    if problems:
        raise SystemExit("The case file is not valid. Run --self-test for the list.")
    key = upstream_key(args.cases, cases, args.upstream)
    if args.only:
        cases = [case for case in cases if args.only in case["name"]]
    cmd, port, label = (None, args.port, args.label or "external") if args.no_start else command(args)
    if args.no_start and not port:
        raise SystemExit("--no-start needs --port")
    address = ("127.0.0.1", port)
    results = []
    restarts = 0
    with contextlib.ExitStack() as stack:
        proc = None if args.no_start else stack.enter_context(server(cmd, port))
        for case in cases:
            if proc is not None and proc.poll() is not None:
                # The server died on the previous case. Say so there and start it again.
                results[-1]["serverExited"] = proc.returncode
                results[-1]["verdict"] = "differ"
                restarts += 1
                stack.close()
                proc = stack.enter_context(server(cmd, port))
            received, closed, reset, error = exchange(
                address, request_bytes(case), case.get("closeWrite", False), continue_bytes(case),
                args.timeout, args.idle)
            seen = observe(received, closed, case, reset, error)
            fields, verdict = compare(case[key], seen, case.get("closeWrite", False))
            results.append({"name": case["name"], "kind": case["kind"], "source": case["source"],
                            "verdict": verdict, "fields": fields, "ours": seen, "upstream": case[key],
                            **({"adapted": case["adapted"]} if "adapted" in case else {})})
            print(f"{verdict:8} {case['name']}", flush=True)
        if proc is not None and proc.poll() is not None and results:
            results[-1]["serverExited"] = proc.returncode
            results[-1]["verdict"] = "differ"
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    report = {
        "suite": key, "server": label, "command": cmd, "port": port,
        "cases": str(Path(args.cases).resolve().relative_to(ROOT)) if Path(args.cases).resolve().is_relative_to(ROOT)
        else str(args.cases),
        "commit": commit, "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "timeout": args.timeout, "idle": args.idle, "restarts": restarts,
        "totals": {verdict: sum(result["verdict"] == verdict for result in results)
                   for verdict in ("agree", "differ", "unknown")},
        "results": results,
    }
    out = Path(args.out) if args.out else Path(args.cases).resolve().parent / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{label}.json").write_text(json.dumps(report, indent=1) + "\n")
    (out / f"{label}.md").write_text(markdown(report))
    print(f"{report['totals']} written to {out / (label + '.md')}")


def cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def show(value):
    return "none" if value is None else json.dumps(value)


def markdown(report):
    key = report["suite"]
    totals = report["totals"]
    lines = [
        f"# {key} cases replayed against {report['server']}", "",
        f"Run on {report['date']} at commit `{report['commit']}` with "
        f"`{' '.join(report['command']) if report['command'] else 'a server that was already running'}`.", "",
        f"{len(report['results'])} cases: {totals['agree']} agree, {totals['differ']} differ, "
        f"{totals['unknown']} unknown. A differ is a difference to explain, not yet a bug.", "",
        "| Case | Kind | Upstream expects | Ours | Verdict |", "|---|---|---|---|---|",
    ]
    for result in report["results"]:
        ours = result["ours"]
        expects = ", ".join(f"{name} {show(field['upstream'])}" for name, field in result["fields"].items()) \
            or "nothing comparable"
        got = "; ".join(ours["lines"]) or "no reply"
        got += ", closed" if ours["closes"] else ", open"
        if ours.get("error"):
            got += f", {ours['error']}"
        if "serverExited" in result:
            got += f", server exited with {result['serverExited']}"
        verdict = result["verdict"]
        differing = [f"{name}: {show(field['upstream'])} vs {show(field['ours'])}"
                     for name, field in result["fields"].items() if field["verdict"] == "differ"]
        if differing:
            verdict += " (" + "; ".join(differing) + ")"
        lines.append(f"| [{cell(result['name'])}]({result['source']}) | {result['kind']} | {cell(expects)} | "
                     f"{cell(got)} | {cell(verdict)} |")
    return "\n".join(lines) + "\n"


# --- self-test ------------------------------------------------------------------

def fake_peer(sock, script):
    """A scripted peer on one end of a socket pair. Used by --self-test only."""
    with sock:
        seen = b""
        for step, value in script:
            if step == "until":
                while value not in seen:
                    chunk = sock.recv(4096)
                    if not chunk:
                        return
                    seen += chunk
                seen = seen.split(value, 1)[1]
            elif step == "eof":
                while sock.recv(4096):
                    pass
            elif step == "send":
                sock.sendall(value)
            elif step == "hold":
                time.sleep(value)


def scripted(script, data, **options):
    import threading
    ours, theirs = socket.socketpair()
    peer = threading.Thread(target=fake_peer, args=(theirs, script))
    peer.start()
    try:
        return converse(ours, data, timeout=2.0, idle=0.3, **options)[:2]
    finally:
        peer.join()


def self_test(paths, wanted):
    failures = 0
    for path in paths:
        problems, summary = validate(path, wanted)
        for problem in problems:
            print(f"{path}: {problem}")
        failures += len(problems)
        if summary:
            print(f"{path}: {summary}")
    # The parser and the comparison, on canned bytes.
    get = {"request": "GET / HTTP/1.1\r\nHost: a\r\n\r\n"}
    hello = b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello"
    chunked = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n"
    bad = b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
    checks = [
        (observe(hello + chunked, False, get)["statuses"], [200, 200]),
        (observe(hello + chunked, False, get)["closes"], False),
        (observe(b"HTTP/1.1 100 Continue\r\n\r\n" + hello, False, get)["interim"], [100]),
        (observe(b"HTTP/1.1 100 Continue\r\n\r\n" + hello, False, get)["served"], 1),
        (observe(b"HTTP/1.1 100 Continue\r\n\r\n", False, get)["status"], None),
        (observe(bad, True, get)["connection"], ["close"]),
        (observe(bad, True, get)["rejected"], True),
        (observe(b"", True, get)["rejected"], True),
        (observe(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n", False, get)["rejected"], False),
        (observe(hello[:-2], True, get).get("incomplete"), True),
        (observe(b"HTTP/1.0 200 OK\r\n\r\nbody", True, get)["version"], "HTTP/1.0"),
        (observe(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n" + bad, True,
                 {"request": "HEAD / HTTP/1.1\r\n\r\n"})["statuses"], [200, 400]),
        (observe(hello + b"junk", False, get)["leftover"], "junk"),
        (compare({"status": 400, "closes": True}, observe(bad, True, get))[1], "agree"),
        (compare({"status": 400, "closes": True}, observe(hello, False, get))[1], "differ"),
        (compare({"status": 200, "statusFrom": "handler", "rejected": False},
                 observe(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n", False, get))[1], "agree"),
        (compare({"status": 200, "statusFrom": "handler"}, observe(hello, False, get))[1], "unknown"),
        (compare({"closes": True}, observe(hello, True, get), close_write=True)[1], "unknown"),
        (compare({"served": 1}, observe(hello + hello, False, get))[1], "differ"),
        (observe(hello + bad, True, get)["refused"], 1),
        (compare({"served": 2, "refused": 0}, observe(hello + bad, True, get))[1], "differ"),
        (compare({"served": 2, "refused": 1}, observe(hello + bad, True, get))[1], "agree"),
        (compare({"connection": ["Keep-Alive"]},
                 observe(b"HTTP/1.0 200 OK\r\nConnection: keep-alive\r\nContent-Length: 0\r\n\r\n", False, get))[1],
         "agree"),
        (request_bytes({"requestParts": [{"text": "a"}, {"repeat": "x", "count": 3}, {"base64": "/w=="}]}),
         b"axxx\xff"),
        (request_bytes({"requestBase64": "R0VUIC8g/w=="}), b"GET / \xff"),
    ]
    # The send and receive loop, over a local socket pair. No port is opened.
    head = b"POST /echo HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\nContent-Length: 1\r\n\r\n"
    proceed = b"HTTP/1.1 100 Continue\r\n\r\n"
    checks += [
        (scripted([("until", b"\r\n\r\n"), ("send", hello)], b"GET / HTTP/1.0\r\n\r\n"), (hello, True)),
        (scripted([("until", b"\r\n\r\n"), ("send", hello), ("hold", 0.8)], get["request"].encode()),
         (hello, False)),
        (scripted([("until", b"\r\n\r\n"), ("send", proceed), ("until", b"x"), ("send", hello), ("hold", 0.8)],
                  head, after_continue=b"x"), (proceed + hello, False)),
        (scripted([("eof", None), ("send", bad)], b"GET / HTTP/1.1\r\nHost", close_write=True), (bad, True)),
        (scripted([("until", b"\r\n\r\n"), ("send", bad)], b"GET / HTTP/1.1\r\n\r\n" + b"x" * (4 << 20)),
         (bad, True)),
    ]
    report = {"suite": "go", "server": "example", "command": ["example", "1"], "commit": "0" * 40,
              "date": "never", "totals": {"agree": 0, "differ": 1, "unknown": 0}, "results": []}
    seen = observe(hello, False, get)
    fields, verdict = compare({"status": 400, "closes": True}, seen)
    report["results"].append({"name": "a|b", "kind": "other", "source": "https://example.invalid/",
                              "verdict": verdict, "fields": fields, "ours": seen})
    checks.append(("| [a\\|b](https://example.invalid/) | other | status 400, closes true | HTTP/1.1 200 OK, open | "
                   "differ (status: 400 vs 200; closes: true vs false) |" in markdown(report), True))
    for index, (got, want) in enumerate(checks):
        if got != want:
            failures += 1
            print(f"runner check {index}: got {got!r}, want {want!r}")
    print(f"{len(checks)} runner checks, {len(paths)} case files, {failures} problems")
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="+", help="a cases.json file. --self-test takes several")
    parser.add_argument("--self-test", action="store_true", help="check the case files and the runner. No server")
    parser.add_argument("--server", choices=["csharp", "blood", "rattle"],
                        help="one of the example servers in tests/library/consumers.py")
    parser.add_argument("--cmd", help="server command. {port} is replaced, or the port is appended")
    parser.add_argument("--port", type=int, help="port for --cmd or --no-start. Overrides the example's port")
    parser.add_argument("--no-start", action="store_true", help="use a server that is already listening on --port")
    parser.add_argument("--label", help="name for the result files. Default: the server name")
    parser.add_argument("--upstream", help="key of the expectation object. Default: the case file's folder name")
    parser.add_argument("--out", help="folder for results. Default: results/ next to the case file")
    parser.add_argument("--only", help="replay only cases whose name contains this text")
    parser.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for a first reply")
    parser.add_argument("--idle", type=float, default=1.0, help="quiet seconds after a reply before the case ends")
    args = parser.parse_args()
    if args.self_test:
        raise SystemExit(self_test(args.cases, args.upstream))
    if len(args.cases) != 1:
        raise SystemExit("Replay one case file at a time.")
    if sum(bool(choice) for choice in (args.server, args.cmd, args.no_start)) != 1:
        raise SystemExit("Pass one of --server, --cmd and --no-start.")
    args.cases = args.cases[0]
    run(args)


if __name__ == "__main__":
    main()
