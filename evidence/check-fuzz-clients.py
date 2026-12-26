"""Check that the response fuzzer catches altered clients within its budget.

Each change loosens or breaks one rule in a copy of one client library. The
fuzzer then runs with the same seed and budget as in verify.sh, and must report
a difference from the other two clients. The unchanged copies of all three must
report none. The Rattle copies are built with rustc, so they carry no native
verdict."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.fuzz import responses

SEED, CASES = 1, 1500
SERVER, WIRE, REPLY, CLIENT, START, TRAILERS = (f"src/csharp/{name}.cs" for name in ("Server", "Wire", "Response", "ClientWire", "StartLine", "Trailers"))
REUSE = "static bool ClientReuse(bool closing, int buffered) => "
EMPTY = "bool empty = headOnly || status is < 200 or 204"
CHANGES = {
    "csharp": {
        "accept a bare LF as a line end": (WIRE, "switch (LineTable.Step(b, afterCR))", "switch (b == 10 ? 3 : LineTable.Step(b, afterCR))"),
        "skip any two bytes after chunk data": (SERVER, "if (afterChunk) await ReadLineBytes(0);",
            "if (afterChunk) for (int skip = 0; skip < 2; skip++) { if (pos == end) await Fill(); pos++; }"),
        "finish a body at the last chunk size": (SERVER, "payloadEnd = await ReadTrailers();", "payloadEnd = [];"),
        "send again after Connection: close": (CLIENT, REUSE + "!closing && buffered == 0;", REUSE + "buffered == 0;"),
        "send again with unread bytes left over": (CLIENT, REUSE + "!closing && buffered == 0;", REUSE + "!closing;"),
        "read a 205 as if it could not have content": (REPLY, EMPTY + " or 304;", EMPTY + " or 205 or 304;"),
        "wait for content after a 304": (REPLY, EMPTY + " or 304;", EMPTY + ";"),
        "take the last of two Content-Length values": (REPLY, "if (length != null || value.Length == 0)", "if (value.Length == 0)"),
        "pass over a 101 that nobody asked for": (REPLY, 'if (status == 101) throw new InvalidDataException("Unexpected switch");', ""),
        "take a status above 599": (START, "if (n is <100 or >599)", "if (n is <100)"),
        "take Content-Length as a trailer": (TRAILERS, 'if (name is "host" or "content-length"', 'if (name is "host"'),
        "keep a tab at the end of a field value": (SERVER, 'return (key, Encoding.Latin1.GetString(s[(k + 1)..].Trim(" \\t"u8)));',
            'return (key, Encoding.Latin1.GetString(s[(k + 1)..].Trim(" "u8)));'),
    },
    "blood": {
        "send again after Connection: close": ("src/blood/connection.blood", "    !closing && buffered == 0\n", "    buffered == 0\n"),
        "send again with unread bytes left over": ("src/blood/connection.blood", "    !closing && buffered == 0\n", "    !closing\n"),
        "read a 205 as if it could not have content": ("src/blood/head.blood", "status == 204 || status == 304\n", "status == 204 || status == 205 || status == 304\n"),
        "take the last of two Content-Length values": ("src/blood/head.blood", "    if msg.sized { return false }\n", "    if msg.sized { digits.clear() }\n"),
        "pass over a 101 that nobody asked for": ("src/blood/head.blood", "if status == 0 || status == 101 { return 0 }", "if status == 0 { return 0 }"),
    },
    "rattle": {
        "send again after Connection: close": ("src/rattle/src/lib.rs", "(!closing && buffered == 0) as u8", "(buffered == 0) as u8"),
        "send again with unread bytes left over": ("src/rattle/src/lib.rs", "(!closing && buffered == 0) as u8", "(!closing) as u8"),
        "read a 205 as if it could not have content": ("src/rattle/src/message.rs", "status == 204 || status == 304 {", "status == 204 || status == 205 || status == 304 {"),
        "take any line after chunk data": ("src/rattle/src/message.rs", "if self.after_data && !line(reader, &mut self.raw, 2)? { return None; }",
            "if self.after_data { line(reader, &mut self.raw, LINE_WIRE)?; }"),
        "finish a body at the last chunk size": ("src/rattle/src/message.rs", "if count == 0 { return read_trailers(r, over); }", "if count == 0 { return Some(Vec::new()); }"),
    },
}
PARTS = {"csharp": ("src/csharp", "examples/client/csharp"), "blood": ("src/blood", "examples/client/blood"), "rattle": ("src/rattle/src", "src/rattle/examples")}
RUSTC = ["rustc", "--edition=2024", "-A", "dead_code", "-O"]
BUILD = {
    "csharp": ("examples/client/csharp", [["dotnet", "build", "-c", "Release", "--disable-build-servers"]]),
    "blood": ("examples/client/blood", [["blood", "build", "-o", "client"]]),
    "rattle": ("src/rattle", [[*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"],
                              [*RUSTC, "--extern", "http11=libhttp11.rlib", "examples/client_example.rs", "-o", "client_example"]]),
}
PROGRAM = {"csharp": "examples/client/csharp/bin/Release/net11.0/ClientExample.dll", "blood": "examples/client/blood/client", "rattle": "src/rattle/client_example"}


def build(root, name, edit=None):
    """Copy one client, change it, build it, and return the command that runs the copy."""
    copy = root / name
    for part in PARTS[name]:
        shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj", "wire", "client", ".blood"))
    for part in ROOT.glob("Directory.*"):
        shutil.copy(part, copy)
    if name == "blood":
        (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/client/blood"] }\n')
    if edit:
        file, old, new = edit
        text = (copy / file).read_text()
        assert text.count(old) == 1, f"{name}: the original text moved: {old}"
        (copy / file).write_text(text.replace(old, new))
    folder, steps = BUILD[name]
    for step in steps:
        done = subprocess.run(step, cwd=copy / folder, text=True, capture_output=True, timeout=600)
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
    program = copy / PROGRAM[name]
    assert program.is_file(), "the altered build would not be tested"
    return [*responses.CLIENTS[name][:-1], str(program)]


def run(commands, stop):
    usual = dict(responses.CLIENTS)
    responses.CLIENTS.update(commands)
    try:
        return responses.run(list(responses.CLIENTS), SEED, CASES, stop=stop)[0]
    finally:
        responses.CLIENTS.update(usual)


only, missed = sys.argv[1:], []
if not only or "nothing" in only:
    with tempfile.TemporaryDirectory() as tmp:
        failures = run({name: build(Path(tmp), name) for name in CHANGES}, 5)
        assert not failures, "\n".join(failures)
        print(f"the unchanged copies: no difference in {CASES} inputs", flush=True)
for name, changes in CHANGES.items():
    for change, edit in changes.items():
        if only and change not in only and name not in only:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            failures = run({name: build(Path(tmp), name, edit)}, 1)
            if not failures:
                missed.append(f"{name}, {change}")
                print(f"MISSED {missed[-1]}: no difference in {CASES} inputs", flush=True)
                continue
            # A client that never leaves is not what these changes do. It would be a stall of the machine.
            assert "no exit in" not in failures[0], f"{name}, {change}: a stall, not a catch\n{failures[0]}"
            print(f"caught {name}, {change}: {failures[0].splitlines()[0][:170]}", flush=True)
assert not missed, f"the fuzzer missed: {'; '.join(missed)}"
