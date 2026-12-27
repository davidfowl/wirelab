"""Check that the client tests reject clients with a check or a rule taken out.

Each change is made in a copy of one library. `tests.library.client_reuse`,
`client_framing`, `client_close`, `client_hold`, `client_shared` or `client_long` must then fail with the
message the change should cause. The Rattle copies are built with rustc and carry no native
verdict. `python evidence/check-client-reuse.py csharp` tries one language."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
UNASKED, ENDED = "8192 bytes: the client sent", "('{}', 'extra bytes'"
REUSE, FRAMING, CLOSE, HOLD, SHARED, LONG = "client_reuse", "client_framing", "client_close", "client_hold", "client_shared", "client_long"
TE, TRAILER = "bad_fields(): sent", "a framing field in the trailers of a reply"
UNSAID, AGAIN = "{}, get: wrote b", "{}, {}: reported"
CS, BL, RS = "src/csharp/", "src/blood/", "src/rattle/src/"
CHANGES = {
    "csharp": {
        "send without looking": (CS + "ClientConnection.cs", "            CheckUnread();\n", "", REUSE, UNASKED),
        "pipeline without looking": (CS + "ClientPipeline.cs", "                CheckUnread();\n", "", REUSE, ENDED.format("pipeline")),
        "upgrade without looking": (CS + "ClientHandoff.cs", "            CheckUnread();\n", "", REUSE, ENDED.format("upgrade")),
        "look only for bytes, not for the end": (CS + "ClientConnection.cs", "network.Socket.Poll(0, SelectMode.SelectRead)", "network.Socket.Available > 0", REUSE,
                                                 "('send', 'end of stream'"),
        "skip empty codings": (CS + "Response.cs", "                    RequireCodingElements(value);\n", "", FRAMING, "a comma after chunked"),
        "take two Transfer-Encoding lines": (CS + "Response.cs", 'if (coded) throw new InvalidDataException("Repeated Transfer-Encoding");', "if (coded) { }", FRAMING, "HEAD, gzip and chunked on two lines"),
        "take two Content-Length lines": (CS + "Response.cs", "if (length != null || value.Length == 0)", "if (value.Length == 0)", FRAMING, "one length on two lines"),
        "do not say close": (CS + "ClientWire.cs", 'if (request.Close) output.Append("Connection: close\\r\\n"u8);', "", CLOSE, UNSAID.format("csharp")),
        "say close and send again": (CS + "ClientConnection.cs", "reusable = keep && !request.Close;", "reusable = keep;", CLOSE, AGAIN.format("csharp", "get")),
        "say close at the end of a pipeline and send again": (CS + "ClientPipeline.cs", "deliver) && !closing;", "deliver) && (true || closing);", CLOSE, AGAIN.format("csharp", "pipeline")),
        "take close before the last request of a pipeline": (CS + "ClientPipeline.cs", "if (request.Close && i + 1 < count)", "if (request.Close && i + 1 < 0)", CLOSE, "csharp, close before the last request"),
        "leave a retired connection open": (CS + "ClientConnection.cs", "try { await DisposeAsync(); }", "try { if (Interlocked.Exchange(ref state, Closed) < 0) await DisposeAsync(); }", HOLD, "left the connection open"),
        "let the caller set TE": (CS + "Application.cs", '"keep-alive", "te", ', '"keep-alive", ', SHARED, TE),
        "take Authorization in a trailer": (CS + "Trailers.cs", ' or "authorization"', "", SHARED, TRAILER),
    },
    "blood": {
        "send without looking": (BL + "connection.blood", "if !client_open(mut client) || ms == 0", "if !client.ready || ms == 0", REUSE, UNASKED),
        "pipeline without looking": (BL + "pipeline.blood", "if !client_open(mut client) || ms == 0", "if !client.ready || ms == 0", REUSE, ENDED.format("pipeline")),
        "upgrade without looking": (BL + "client_handoff.blood", "let idle = client_open(mut client)", "let idle = client.ready", REUSE, ENDED.format("upgrade")),
        "skip empty codings": (BL + "head.blood", " == 0 && msg.empty_items == 0", " == 0", FRAMING, "a comma after chunked"),
        "take two Transfer-Encoding lines": (BL + "head.blood", 'if msg.coded && same(name, "transfer-encoding") { return false }', "", FRAMING, "HEAD, gzip and chunked on two lines"),
        "take two Content-Length lines": (BL + "head.blood", "    if msg.sized { return false }\n", "    if msg.sized { digits.clear() }\n", FRAMING, "one length on two lines"),
        "do not say close": (BL + "connection.blood", '    if req.close { tx.push_str("Connection: close\\r\\n") }\n', "", CLOSE, UNSAID.format("blood")),
        "say close and send again": (BL + "connection.blood", "\n    client.ready = state.ready && !req.close\n", "\n    client.ready = state.ready\n", CLOSE, AGAIN.format("blood", "get")),
        "say close after an upload and send again": (BL + "connection.blood", "{ client.ready = state.ready && !req.close }", "{ client.ready = state.ready }", CLOSE, AGAIN.format("blood", "upload")),
        "refuse another send but leave the connection open": (BL + "connection.blood", "    defer { client_retire(mut client) }\n    let ms", "    let ms", CLOSE, "expected the end of the stream"),
        "say close at the end of a pipeline and send again": (BL + "pipeline.blood", "client.ready = !requests[i].close", "client.ready = true", CLOSE, AGAIN.format("blood", "pipeline")),
        "take close before the last request of a pipeline": (BL + "pipeline.blood", "        if req.close && i + 1 < requests.len() { return false }\n", "", CLOSE, "blood, close before the last request"),
        "leave a connection open after a pipeline": (BL + "pipeline.blood", "    defer { client_retire(mut client) }\n", "", HOLD, "left the connection open"),
        "read a long reply to its end directly": (BL + "connection.blood", "LAST_READ_BYTES: u64 = 4096", "LAST_READ_BYTES: u64 = 0", LONG, "left the extra byte unread"),
        "take a cut long reply": (BL + "connection.blood", "end - body.len())? == 0 { return .None }", "end - body.len())? == 0 { return .Some(0) }", LONG, "accepted a cut reply"),
        "let the caller set TE": (BL + "request_once.blood", '&& !same(d, "te") ', "", SHARED, TE),
        "take Authorization in a trailer": (BL + "request.blood", '|| same(name, "authorization") ', "", SHARED, TRAILER),
    },
    "rattle": {
        "never look": (RS + "connection.rs", "{ shutdown::unread(self, 0) }", "{ Ok(false) }", REUSE, UNASKED),
        "skip empty codings": (RS + "message.rs", "if value.split(|&c| c == b',').any(", "if response_to.is_none() && value.split(|&c| c == b',').any(", FRAMING, "a comma after chunked"),
        "take two Transfer-Encoding lines": (RS + "message.rs", "if coded { return None; }", "if response_to.is_none() && coded { return None; }", FRAMING, "HEAD, gzip and chunked on two lines"),
        "take two Content-Length lines": (RS + "message.rs", "if canonical.is_some() || value.is_empty()", "if value.is_empty()", FRAMING, "one length on two lines"),
        "do not say close": (RS + "connection.rs", '            Response::append_field(head, "Connection", b"close", 0)?;\n', "", CLOSE, UNSAID.format("rattle")),
        "say close and send again": (RS + "connection.rs", "if !request.close && outbound::client_reuse", "if outbound::client_reuse", CLOSE, AGAIN.format("rattle", "get")),
        "say close at the end of a pipeline and send again": (RS + "connection.rs", "if !request.close { self.reader = Some(reader); }", "self.reader = Some(reader);", CLOSE, AGAIN.format("rattle", "pipeline")),
        "take close before the last request of a pipeline": (RS + "connection.rs", "if request.close && i + 1 < requests.len()", "if request.close && i + 1 < 0", CLOSE, "rattle, close before the last request"),
        "leave a connection open after late bytes": (RS + "connection.rs", "        if self.used && reader.get_ref().unread()? {\n", "        if self.used && reader.get_ref().unread()? {\n            std::mem::forget(reader);\n", HOLD, "left the connection open"),
        "read a long reply to its end directly": (RS + "connection.rs", "const LAST: usize = 4096;", "const LAST: usize = 0;", LONG, "left the extra byte unread"),
        "take a cut long reply": (RS + "connection.rs", "if count == 0 || count > end - filled { return None; }", "if count == 0 { body.truncate(filled); return Some(0); }", LONG, "accepted a cut reply"),
        "believe a promised length": (RS + "connection.rs", "if size / 2 <= filled { size }", "if size >= filled { size }", LONG, "a promise of 16 MiB"),
        "let the caller set TE": (RS + "connection.rs", '"connection", "te", ', '"connection", ', SHARED, TE),
        "take Authorization in a trailer": (RS + "message.rs", ' | "expect" | "authorization"', ' | "expect"', SHARED, TRAILER),
    },
}
RUSTC = ["rustc", "--edition=2024", "-A", "dead_code", "-O"]
PARTS = {"csharp": ("src/csharp", "examples/client/csharp", "tests/library/csharp"),
         "blood": ("src/blood", "examples/client/blood", "tests/library/blood"),
         "rattle": ("src/rattle",)}
DOTNET = ["dotnet", "build", "-c", "Release", "--disable-build-servers"]
BUILD = {
    "csharp": [("examples/client/csharp", DOTNET), ("tests/library/csharp", DOTNET)],
    "blood": [("examples/client/blood", ["blood", "build", "-o", "client"]), ("tests/library/blood", ["blood", "build", "-o", "checks"])],
    "rattle": [("src/rattle", [*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"]),
               ("src/rattle", [*RUSTC, "--extern", "http11=libhttp11.rlib", "examples/client_example.rs", "-o", "client_example"]),
               ("src/rattle", [*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "handler_checks"])],
}
# Runs one test module against the programs in the copy.
RUN = """import socket, sys
from pathlib import Path
from tests.library import clients
copy, name, module = sys.argv[1:]
def moved(command):
    parts = [str(Path(copy) / part.replace("bazel-bin/", "")) if "/" in part else part for part in command]
    assert Path(parts[-1]).is_file(), parts
    return parts
command, checks = moved(clients.CLIENTS[name]), moved(clients.STREAMING[name])
with socket.create_server(("127.0.0.1", 0)) as listener:
    listener.settimeout(10)
    if module == "client_reuse":
        from tests.library import client_reuse as test
        for size in test.SIZES: test.together(listener, command, size)
        for kind in test.KINDS:
            for event in test.EVENTS: test.later(listener, checks, kind, event)
    elif module == "client_close":
        from tests.library import client_close as test
        test.check(listener, name, checks)
    elif module in ("client_hold", "client_shared"):
        from tests.library import client_hold, client_shared
        found = client_hold.failures(checks, first=True) if module == "client_hold" else client_shared.failures(command, client_shared.CASES)
        assert not found, found
        if module == "client_shared": client_shared.bad_fields(checks)
    elif module == "client_long":
        from tests.library import client_long as test
        test.run(name, checks)
    else:
        from tests.library import client_framing as test
        test.check(listener, name, command)
"""


def run(name, edit):
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "wirelab"
        for part in PARTS[name]:
            shutil.copytree(ROOT / part, copy / part, symlinks=True, ignore=shutil.ignore_patterns(
                "bin", "obj", ".blood", "wire", "client", "checks" if name == "blood" else "wire", "bazel-*", "compat", "tests"))
        for part in [*ROOT.glob("Directory.*"), ROOT / "global.json"]:
            shutil.copy(part, copy)
        (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/client/blood", "tests/library/blood"] }\n')
        if edit:
            file, old, new = edit[:3]
            text = (copy / file).read_text()
            assert text.count(old) == 1, f"{name}: the original text moved: {old!r}"
            (copy / file).write_text(text.replace(old, new))
        for folder, command in BUILD[name]:
            done = subprocess.run(command, cwd=copy / folder, text=True, capture_output=True, timeout=600)
            if done.returncode:
                raise RuntimeError(done.stdout + done.stderr)
        results = []
        for module in [edit[3]] if edit else [REUSE, FRAMING, CLOSE, HOLD, SHARED, LONG]:
            done = subprocess.run([sys.executable, "-c", RUN, str(copy), name, module], cwd=ROOT, text=True, capture_output=True, timeout=300)
            results.append(done.stderr.strip().splitlines()[-1] if done.returncode else "")
        return results


pool = ThreadPoolExecutor(2)
for name in sys.argv[1:] or CHANGES:
    plain = pool.submit(run, name, None)
    altered = [pool.submit(run, name, edit) for edit in CHANGES[name].values()]
    results = plain.result()
    assert results == [""] * 6, f"the unchanged {name} copy: {results}"
    print(f"the unchanged {name} copy passed", flush=True)
    for (change, edit), future in zip(CHANGES[name].items(), altered, strict=True):
        result, = future.result()
        assert edit[4] in result, f"{name}, {change}: expected {edit[4]!r}, got {result!r}"
        print(f"caught {name}, {change}: {result[:150]}", flush=True)
