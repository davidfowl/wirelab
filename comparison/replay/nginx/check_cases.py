"""Check cases.json without a network or a server.

Checks the schema, that every request decodes to bytes, that names are
unique and that every permalink is pinned to the recorded nginx-tests
commit. Checks that each adapted copy holds exactly the bytes its original
says it should. When comparison/sources/nginx-tests is checked out at that
commit it also checks that each cited line range exists in the cited file.
"""
import base64
import json
from pathlib import Path
import re
import subprocess
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
PIN = "a4a6bbd1163ea0dc833ef5d22dcbe635c505833b"
LINK = re.compile(r"https://github\.com/nginx/nginx-tests/blob/([0-9a-f]{40})/([A-Za-z0-9_./-]+)#L(\d+)(?:-L(\d+))?")
KINDS = {"framing", "request-line", "headers", "host", "expect", "persistence", "limits", "other"}
TOP = {
    "name": str, "source": str, "helper": str, "request": str, "requestBase64": str, "version": str,
    "lineEndings": str, "requestCrlf": str, "requestCrlfBase64": str, "path_neutral": bool,
    "requestAdapted": str, "requestAdaptedBase64": str, "requestAdaptedCrlf": str,
    "requestAdaptedCrlfBase64": str, "nginx": dict, "kind": str, "adapted": str,
}
COPY = {"name", "source", "kind", "request", "requestBase64", "adapted", "nginx"}
SUFFIX = re.compile(r" \[adapted: (/echo|/)?(?:, )?(CRLF)?\]$")
NGINX = {
    "status": int, "statusFrom": str, "rejected": bool, "closes": bool, "served": int, "interim": list,
    "inferred": list, "note": str, "not_status": int, "wanted_status": int, "todo": bool, "since": str,
    "parser": str, "host": str, "body_echo": bool, "header_dropped": bool, "dynamic_port": bool,
}
TARGET = re.compile(rb"^([^ ]* +)([^ \r]+)([ \r].*|)$", re.DOTALL)
errors = []


def fail(case, text):
    errors.append(f"{case.get('name', '?')}: {text}")


def typed(case, obj, allowed, where):
    for key, value in obj.items():
        if key not in allowed:
            fail(case, f"unknown {where} field {key}")
        elif type(value) is not allowed[key]:
            fail(case, f"{where} field {key} has the wrong type")


def payload(case, key):
    """Return the bytes for key, held either as ASCII text or as base64."""
    text, b64 = case.get(key), case.get(key + "Base64")
    if (text is None) == (b64 is None):
        return None
    if text is not None:
        if not text.isascii():
            fail(case, f"{key} holds non-ASCII text. Use {key}Base64")
            return None
        return text.encode("ascii")
    try:
        data = base64.b64decode(b64, validate=True)
    except ValueError:
        fail(case, f"{key}Base64 does not decode")
        return None
    if data.isascii():
        fail(case, f"{key}Base64 is plain ASCII. Use {key}")
    return data


def bare_lf(data):
    return len(re.findall(rb"(?<!\r)\n", data))


def endings(data):
    crlf, lf = data.count(b"\r\n"), bare_lf(data)
    return "mixed" if crlf and lf else "lf" if lf else "crlf" if crlf else "none"


def to_crlf(data):
    return re.sub(rb"(?<!\r)\n", b"\r\n", data)


def same_but_target(case, original, adapted):
    """Every line that differs may differ only in the request target."""
    a, b = original.split(b"\n"), adapted.split(b"\n")
    if len(a) != len(b):
        return fail(case, "requestAdapted changes the number of lines")
    for x, y in zip(a, b):
        if x == y:
            continue
        mx, my = TARGET.match(x), TARGET.match(y)
        if not (mx and my and mx.group(1) == my.group(1) and mx.group(3) == my.group(3) and
                my.group(2) in (b"/", b"/echo")):
            return fail(case, "requestAdapted changes more than the request target")


sources = root / "comparison/sources/nginx-tests"
have_sources = False
if (sources / "lib/Test/Nginx.pm").is_file():
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=sources, capture_output=True, text=True).stdout.strip()
    have_sources = head == PIN
line_counts = {}


def link(case, key):
    match = LINK.fullmatch(case.get(key, ""))
    if not match:
        return fail(case, f"{key} is not an nginx-tests permalink with a line range")
    rev, file, start, end = match.groups()
    start, end = int(start), int(end or start)
    if rev != PIN:
        return fail(case, f"{key} is pinned to {rev}, expected {PIN}")
    if not 1 <= start <= end:
        return fail(case, f"{key} has an empty line range")
    if have_sources:
        if file not in line_counts:
            path = sources / file
            line_counts[file] = len(path.read_bytes().splitlines()) if path.is_file() else 0
        if end > line_counts[file]:
            fail(case, f"{key} cites lines past the end of {file}")


lock = (root / "evidence/sources.lock").read_text()
if f"nginx/nginx-tests lib {PIN}" not in lock:
    errors.append("evidence/sources.lock no longer pins nginx-tests to " + PIN)

cases = json.loads((here / "cases.json").read_text())
if not isinstance(cases, list) or not all(isinstance(case, dict) for case in cases):
    raise SystemExit("cases.json must be a list of objects")
names = set()
by_name = {case.get("name"): case for case in cases}
copies = 0
for case in cases:
    typed(case, case, TOP, "case")
    if case.get("name") in names:
        fail(case, "duplicate name")
    names.add(case.get("name"))
    if "adapted" in case:
        # A copy for the runner: the original's preferred bytes and nothing new.
        copies += 1
        suffix = SUFFIX.search(case.get("name", ""))
        original = by_name.get(case["name"][:suffix.start()]) if suffix and suffix.group(0) != " [adapted: ]" else None
        if original is None or "adapted" in original:
            fail(case, "an adapted copy must be named '<original name> [adapted: ...]'")
            continue
        if set(case) - COPY:
            fail(case, "an adapted copy holds only name, source, kind, request, adapted and nginx")
        if any(case.get(key) != original.get(key) for key in ("source", "kind", "nginx")):
            fail(case, "an adapted copy must repeat its original's source, kind and nginx")
        want = payload(original, "request")
        target = payload(original, "requestAdapted") if original.get("path_neutral") else None
        target_changed = target is not None and target != want
        crlf_changed = "requestCrlf" in original or "requestCrlfBase64" in original
        if target_changed:
            want = target
        if crlf_changed:
            want = to_crlf(want)
        got = payload(case, "request")
        if got is None or got != want or got == payload(original, "request"):
            fail(case, "request is not the original with its target and line ending changes applied")
        if bool(suffix.group(1)) != target_changed or bool(suffix.group(2)) != crlf_changed:
            fail(case, "the name does not say what was changed")
        if (("request target changed" in case["adapted"]) != target_changed or
                ("bare LF changed to CRLF" in case["adapted"]) != crlf_changed):
            fail(case, "adapted does not say what was changed")
        continue
    for key in ("name", "source", "nginx", "kind", "version", "lineEndings"):
        if key not in case:
            fail(case, f"missing {key}")
    if not re.match(r"[a-z0-9_]+\.t: \S", case.get("name", "")):
        fail(case, "name must start with the test file and a colon")
    elif "/" + case["name"].split(":")[0] + "#" not in case.get("source", ""):
        fail(case, "name and source cite different files")
    if case.get("kind") not in KINDS:
        fail(case, "unknown kind")
    link(case, "source")
    if "helper" in case:
        link(case, "helper")

    request = payload(case, "request")
    if request is None:
        fail(case, "needs exactly one of request and requestBase64")
        continue
    if not request:
        fail(case, "empty request")
    if case.get("lineEndings") != endings(request):
        fail(case, "lineEndings does not match the request bytes")
    first = request.split(b"\n")[0]
    seen = re.search(rb" HTTP/(1\.[01])(?:\r|$)", first)
    if case.get("version") in ("1.0", "1.1") and (not seen or seen.group(1).decode() != case["version"]):
        fail(case, "version does not match the first request line")
    if seen and seen.group(1).decode() != case.get("version"):
        fail(case, "first request line is HTTP/1.x but version says otherwise")

    has_crlf = "requestCrlf" in case or "requestCrlfBase64" in case
    if has_crlf:
        crlf = payload(case, "requestCrlf")
        if crlf != to_crlf(request) or crlf == request:
            fail(case, "requestCrlf must be the request with each bare LF turned into CRLF")
    adapted_keys = [key for key in case if key.startswith("requestAdapted")]
    if case.get("path_neutral") is True:
        adapted = payload(case, "requestAdapted")
        if adapted is None:
            fail(case, "path_neutral needs exactly one of requestAdapted and requestAdaptedBase64")
            continue
        same_but_target(case, request, adapted)
        for line in adapted.split(b"\n"):
            match = re.match(rb"^[A-Za-z\x00]* +(/[^ \r]*)[ \r].*HTTP/", line + b"\r")
            if match and match.group(1) not in (b"/", b"/echo"):
                fail(case, "requestAdapted keeps a target other than / or /echo")
        has_adapted_crlf = "requestAdaptedCrlf" in case or "requestAdaptedCrlfBase64" in case
        if has_adapted_crlf != has_crlf:
            fail(case, "requestAdaptedCrlf must be present exactly when requestCrlf is")
        elif has_crlf and payload(case, "requestAdaptedCrlf") != to_crlf(adapted):
            fail(case, "requestAdaptedCrlf must be requestAdapted with each bare LF turned into CRLF")
    elif "path_neutral" in case or adapted_keys:
        fail(case, "requestAdapted fields need path_neutral true, and path_neutral is true or absent")

    nginx = case.get("nginx", {})
    typed(case, nginx, NGINX, "nginx")
    if not nginx.get("note", "").strip():
        fail(case, "nginx.note is missing")
    for key in ("status", "not_status", "wanted_status"):
        if key in nginx and not 100 <= nginx[key] <= 599:
            fail(case, f"nginx.{key} is not a status code")
    if "served" in nginx and nginx["served"] < 1:
        fail(case, "nginx.served must be at least 1")
    if "since" in nginx and not re.fullmatch(r"\d+\.\d+\.\d+", nginx["since"]):
        fail(case, "nginx.since is not a version")
    if not {"status", "not_status", "wanted_status", "interim", "closes", "header_dropped"} & nginx.keys():
        fail(case, "nginx has no checkable expectation")
    if nginx.get("statusFrom", "handler") != "handler":
        fail(case, "nginx.statusFrom can only be 'handler'")
    if nginx.get("interim", []) not in ([], [100]):
        fail(case, "nginx.interim must be [] or [100]")
    if any(field not in nginx for field in nginx.get("inferred", [])):
        fail(case, "nginx.inferred names a field that is not recorded")
    if ("todo" in nginx) != ("wanted_status" in nginx) or ("todo" in nginx and "status" in nginx):
        fail(case, "a TODO case records wanted_status and no status")
    variant = (case.get("path_neutral") and payload(case, "requestAdapted") != request) or has_crlf
    if bool(variant) != (any(name.startswith(case["name"] + " [adapted: ") for name in by_name)):
        fail(case, "a case has an adapted copy exactly when its target or line endings can be adapted")

if errors:
    print("\n".join(errors))
    sys.exit(1)
kinds = {}
for case in cases:
    if "adapted" not in case:
        kinds[case["kind"]] = kinds.get(case["kind"], 0) + 1
print(f"{len(cases) - copies} cases from nginx-tests:",
      ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items())))
print(f"{copies} adapted copies for the runner, {len(cases)} entries in all.")
print("Line ranges checked against the pinned checkout." if have_sources
      else "nginx-tests is not checked out at the pin, so line ranges were not checked against the files.")
