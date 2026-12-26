"""Check that the client tests reject clients with a check or a rule taken out.

Each change is made in a copy of one library. `tests.library.client_reuse` or
`tests.library.client_framing` must then fail with the message the change
should cause. The Rattle copies are built with rustc and carry no native
verdict. `python evidence/check-client-reuse.py csharp` tries one language."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
UNASKED, ENDED = "8192 bytes: the client sent", "('{}', 'extra bytes'"
REUSE, FRAMING = "client_reuse", "client_framing"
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
    },
    "blood": {
        "send without looking": (BL + "connection.blood", "if !client_open(mut client) || ms == 0", "if !client.ready || ms == 0", REUSE, UNASKED),
        "pipeline without looking": (BL + "pipeline.blood", "if !client_open(mut client) || ms == 0", "if !client.ready || ms == 0", REUSE, ENDED.format("pipeline")),
        "upgrade without looking": (BL + "client_handoff.blood", "let idle = client_open(mut client)", "let idle = client.ready", REUSE, ENDED.format("upgrade")),
        "skip empty codings": (BL + "head.blood", " == 0 && msg.empty_items == 0", " == 0", FRAMING, "a comma after chunked"),
        "take two Transfer-Encoding lines": (BL + "head.blood", 'if msg.coded && same(name, "transfer-encoding") { return false }', "", FRAMING, "HEAD, gzip and chunked on two lines"),
        "take two Content-Length lines": (BL + "head.blood", "    if msg.sized { return false }\n", "    if msg.sized { digits.clear() }\n", FRAMING, "one length on two lines"),
    },
    "rattle": {
        "never look": (RS + "connection.rs", "{ shutdown::wait_peer(self, Duration::ZERO) }", "{ Ok(false) }", REUSE, UNASKED),
        "skip empty codings": (RS + "message.rs", "if value.split(|&c| c == b',').any(", "if response_to.is_none() && value.split(|&c| c == b',').any(", FRAMING, "a comma after chunked"),
        "take two Transfer-Encoding lines": (RS + "message.rs", "if coded { return None; }", "if response_to.is_none() && coded { return None; }", FRAMING, "HEAD, gzip and chunked on two lines"),
        "take two Content-Length lines": (RS + "message.rs", "if canonical.is_some() || value.is_empty()", "if value.is_empty()", FRAMING, "one length on two lines"),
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
        for module in [edit[3]] if edit else [REUSE, FRAMING]:
            done = subprocess.run([sys.executable, "-c", RUN, str(copy), name, module], cwd=ROOT, text=True, capture_output=True, timeout=300)
            results.append(done.stderr.strip().splitlines()[-1] if done.returncode else "")
        return results


for name in sys.argv[1:] or CHANGES:
    results = run(name, None)
    assert results == ["", ""], f"the unchanged {name} copy: {results}"
    print(f"the unchanged {name} copy passed", flush=True)
    for change, edit in CHANGES[name].items():
        result, = run(name, edit)
        assert edit[4] in result, f"{name}, {change}: expected {edit[4]!r}, got {result!r}"
        print(f"caught {name}, {change}: {result[:150]}", flush=True)
