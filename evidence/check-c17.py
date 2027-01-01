"""Conservative changes to C decisions must fail at their intended assertions.

Compile one changed translation unit in a temporary directory. Neither
compilation failure, a different assertion nor a timeout counts as detection.
"""
import argparse
import os
from pathlib import Path
import resource
import signal
import socket
import sys
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parents[1] / "src/c"
CORE = SOURCE / "core"
READER = "reader syntax framing body target options exchange".split()
CONNECTION = ["connection", "echo"]
# (unit, original, replacement, observer, required assertion fragment)
CASES = {
    "method-status": ("syntax", "? 501 : 400", "? 414 : 400", "scan",
                      "wl_long_status(&s) == 501"),
    "target-status": ("syntax", "? 414 : 400", "? 400 : 400", "scan",
                      "wl_long_status(&s) == 414"),
    "one-letter-field": ("syntax", "c->pos - first == 1", "c->pos - first <= 2", "scan",
                         "field.name.len == 1"),
    "version-text": ("connection", "if (status == 505) reply.content",
                     "if (false) reply.content", "connection", "c.pending.len == sizeof required - 1"),
    "line-limit": ("reader", "len >= WL_LINE", "len >= WL_LINE - 1", "scan",
                   "wl_long_status(&s) == 414"),
    "field-count": ("reader", "s->count >= WL_FIELDS +", "s->count >= WL_FIELDS - 1 +", "scan",
                    "WL_FIELDS * 4, true) == WL_MORE"),
    "section-size": ("reader", "s->used >= WL_SECTION", "s->used >= WL_SECTION - 1", "scan",
                     "WL_SECTION, false) == WL_COMPLETE"),
    "line-split": ("reader", "if (result != WL_MORE) return result;",
                   "if (result != WL_MORE) { input->pos = input->n; return result; }",
                   "scan", "c.data + c.pos == wire + end"),
    "transfer-parameter": ("options", "parameters(&c, true)", "parameters(&c, false)", "head",
                           "status == WL_MORE"),
    "authority-form": ("target", "out->form = WL_AUTHORITY;", "return 400;", "target",
                       "status == (expected ? expected : WL_COMPLETE)"),
    "switch-screen": ("exchange", "return wl_eligible_table[index];",
                      "return !tunnel && wl_eligible_table[index];", "exchange", "choice) == expected"),
    "handoff-gate": ("exchange", "wl_publish_table[index] ?", "wl_publish_table[index] && !done ?",
                     "exchange", "&x) == expected"),
    "pipeline": ("exchange", "wl_reuse_table[index] ?", "wl_reuse_table[index] && !done ?",
                 "exchange", "&x) == expected"),
    "body-budget": ("connection", "if (left < bytes)", "if (left <= bytes)", "connection",
                    "left == 0"),
    "body-storage": ("connection", "if (cap > c->charge) cap = c->charge;",
                     "if (cap > c->charge) cap = c->charge + 1;", "connection", "c.capacity == 3"),
    "grant": ("connection", "if (c->head.options.invitation &&",
              "if (c->head.options.invitation == 2 &&", "connection", "c.stage == WL_GRANT"),
    "body-rate": ("connection", "(c->size / 65536)", "(c->size / 65537)", "connection",
                  "c.deadline == 31001"),
    "short-stream-close": ("connection", "if (!produce(c)) {", "if (!produce(c)) { return false;",
                           "connection", "wl_written(&c, 6, 3)"),
    "hint-final-clock": ("connection", "if (!c->hints) c->deadline = until(now, c->config.write_ms);\n    c->stage",
                         "c->deadline = until(now, c->config.write_ms);\n    c->stage", "connection",
                         "c.deadline == 101 && c.stage == WL_REPLY_HEAD"),
    "hint-legacy-count": ("connection", "c->interim++;\n    c->hints++;",
                          "if (!c->head.plan.request.legacy) c->interim++;\n    c->hints++;",
                          "connection", "wl_drive(&c, &in, false, 3) == WL_WRITE && calls == 1"),
    "write-deadline": ("connection", "if (now >= c->deadline) {\n        c->stage = WL_BROKEN;\n        return false;\n    }\n    if (c->output.len)",
                       "if (now + 1 >= c->deadline) {\n        c->stage = WL_BROKEN;\n        return false;\n    }\n    if (c->output.len)", "connection",
                       "wl_written(&c, 1, 60999)"),
    # #436. Which end of a reply is reset.
    "whole-but-late": ("connection", "c->partial = !whole(c);", "c->partial = true || !whole(c);", "connection",
                       "c.partial == (late < size)"),
    "body-still-owed": ("connection", "if (c->stage == WL_REPLY_HEAD && c->pending.len) return false;",
                        "", "connection", "c.partial == (late < size)"),
    "last-chunk-still-owed": ("connection", "!c->chunked && c->produced == c->stream.length",
                              "c->produced == 3", "connection", "c.partial == (late < size)"),
    "failed-producer": ("connection", "                c->partial = false;\n", "", "connection", "!c.partial && outcome"),
}


# Shared public rows, with the complete mismatch required on the changed server.
SOCKET_CASES = {
    "quoted-comma": (r'Authorization: Digest username="a, Basic b", realm="x\", y", nc=1 , qop = auth',
                     "status 400, expected 200"),
    "leading-line": ("one empty line before the request", "status 400, expected 200"),
    "error-text": ("space inside Content-Length", "the error reply has a body of 3 bytes"),
    "method-status": ("a method of 9000 bytes", "status 414, expected 501"),
    "target-status": ("a long target after an empty line", "status 400, expected 414"),
    "version-limit-status": ("a request line of 8193 bytes", "status 400, expected 414"),
    "one-letter-field": ("a field name of one letter", "status 400, expected 200"),
    "version-text": ("HTTP/2.0 gets a short text", "body b''"),
    "field-status": ("101 field lines", "status 400, expected 431"),
    "section-status": ("a head of 65537 bytes", "status 400, expected 431"),
}
# The reader uses the same status decisions in the head and in trailers.
TRAILERS = {
    "field-status": "101 trailer lines",
    "section-status": "a trailer section of 65537 bytes",
}
SOCKET_ONLY = {
    "quoted-comma": ("options", "if (b == '\"') return true;",
                     "if (b == '\"' || b == ',') return b != ',';"),
    "leading-line": ("reader", "if (s->skipped) return WL_BAD;", "return WL_BAD;"),
    "error-text": ("connection", "if (status == 505) reply.content",
                   "if (status == 400) reply.content = (struct wl_bytes){required, 3};"
                   " else if (status == 505) reply.content"),
    "version-limit-status": ("syntax", "if (!inside) return 414;", "if (!inside) return 400;"),
    "field-status": ("reader", "!s->trailers) return WL_TOO_MANY;",
                     "!s->trailers) return WL_BAD;"),
    "section-status": ("reader", "? WL_TOO_MANY : WL_MORE", "? WL_BAD : WL_MORE"),
}


TARGET_CASES = {
    "https-status": ("connection", "return refuse(c, 421, now);", "return refuse(c, 400, now);",
                     "c: https target: status [400]"),
    "scheme-case": ("target", "wl_lower(b) != (uint8_t)*prefix++", "b != (uint8_t)*prefix++",
                    "c: absolute-form, scheme in capitals: /authority gave [(400, b'')], expected b'b.test'"),
}


def observe(exe, cases, trailers=False):
    from tests.interop import server
    from tests.library import cve_public
    from tests.library.framing_edges import CASES as rows, check_case

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with server([str(exe), str(port)], port):
        for name in cases:
            if trailers:
                [row] = [item for item in cve_public.CASES if item[1] == TRAILERS[name]]
                cve_public.check_case(port, *row[2:])
                continue
            label, _ = SOCKET_CASES[name]
            [row] = [item for item in rows if item[0] == label]
            check_case("c", port, label, *row[2:])


def check(work, reader, sockets):
    units = READER if reader else READER + CONNECTION
    if sockets:
        units += ["listener"]
        sys.path.insert(0, str(SOURCE.parents[1]))
    flags = [os.environ.get("CC", "cc"), "-std=c17", "-Wall", "-Wextra", "-Wpedantic",
             "-Werror", "-pthread", "-O2", "-I", str(CORE), "-I", str(SOURCE / "handlers")]
    env = dict(os.environ, LC_ALL="C")
    sources = {unit: CORE / (unit + ".c") for unit in units}
    sources["echo"] = SOURCE / "handlers/echo.c"
    objects = {unit: work / (unit + ".o") for unit in units}
    for unit, obj in objects.items():
        subprocess.run([*flags, "-c", sources[unit], "-o", obj], check=True)

    def link(test, changed=None):
        exe = work / ("changed" if changed else "observe")
        inputs = [work / "change.o" if name == changed else obj for name, obj in objects.items()]
        folder = SOURCE / ("fixtures" if test in ("listener", "duplex") else "tests")
        subprocess.run([*flags, folder / f"test_{test}.c", *inputs, "-o", exe], check=True)
        return exe

    def run(test, changed=None):
        exe = link(test, changed)
        return subprocess.run([exe], cwd=work, env=env, text=True, capture_output=True, timeout=10)

    def altered(unit, old, new, name):
        original = sources[unit].read_text()
        if original.count(old) != 1:
            raise ValueError(f"{name} expected one source site")
        path = work / "change.c"
        path.write_text(original.replace(old, new))
        subprocess.run([*flags, "-c", path, "-o", work / "change.o"], check=True)

    failures = []
    passed = set()
    if sockets:
        original_exe = link("listener")
        observe(original_exe, SOCKET_CASES)
        observe(original_exe, TRAILERS, trailers=True)
        from tests.interop import server
        from tests.library import targets
        from tests.library.isolation import OverCapacity, capacity
        from tests.library.outcomes import free_port

        port = free_port()

        def check_targets(exe):
            targets.APPS["c"] = ([str(exe), "--targets"], port)
            targets.check("c")

        check_targets(original_exe)
        for name, (unit, old, new, mismatch) in TARGET_CASES.items():
            altered(unit, old, new, name)
            try:
                check_targets(link("listener", unit))
            except AssertionError as error:
                if str(error) != mismatch:
                    raise
                print(f"{name} detected by targets", flush=True)
            else:
                failures.append(f"targets missed {name}")
        with server([str(original_exe), str(port)], port):
            capacity(("127.0.0.1", port), 512)
        altered("listener", "wl_defaults(handler), 8, 512,", "wl_defaults(handler), 8, 513,",
                "one-extra-slot")
        with server([str(link("listener", "listener")), str(port)], port):
            try:
                capacity(("127.0.0.1", port), 512)
            except OverCapacity:
                print("one-extra-slot detected by isolation", flush=True)
            else:
                failures.append("isolation missed one-extra-slot")
        from tests.library import cut_replies, duplex

        def check_cut(exe):
            duplex.APPS["c"] = ([str(exe)], 0)
            with duplex.host("c", "write") as cut_port:
                cut_replies.given_up(cut_port)

        check_cut(link("duplex"))
        altered("listener", "if (seat->session->http.partial)", "if (false)", "ordinary-close")
        try:
            check_cut(link("duplex", "listener"))
        except AssertionError as error:
            if "the kernel holds" not in str(error):
                raise
            print("ordinary-close detected by cut_replies", flush=True)
        else:
            failures.append("cut_replies missed ordinary-close")
    for name in SOCKET_CASES if sockets else CASES:
        if sockets:
            unit, old, new = SOCKET_ONLY[name] if name in SOCKET_ONLY else CASES[name][:3]
        else:
            unit, old, new, test, witness = CASES[name]
        if unit not in units:
            continue
        if not sockets and test not in passed:
            run(test).check_returncode()
            passed.add(test)
        altered(unit, old, new, name)
        if sockets:
            label, reason = SOCKET_CASES[name]
            exe = link("listener", unit)
            checks = [(label, False, f"c, {label}: {reason}")]
            if name in TRAILERS:
                checks.append((TRAILERS[name], True, reason))
            for case, trailer, mismatch in checks:
                try:
                    observe(exe, [name], trailers=trailer)
                except AssertionError as error:
                    if str(error) != mismatch:
                        raise
                    print(f"{name} detected by {case}", flush=True)
                else:
                    failures.append(f"{name} missed by {case}")
            continue
        result = run(test, unit)
        if result.returncode != -signal.SIGABRT or witness not in result.stderr:
            failures.append(f"{name} missed its witness in {test}: {result.stderr}")
            continue
        print(f"{name} detected by {test}", flush=True)
    if failures:
        raise RuntimeError("\n".join(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reader", action="store_true")
    mode.add_argument("--sockets", action="store_true")
    if not __debug__:
        parser.error("observers require assertions")
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder), args.reader, args.sockets)
