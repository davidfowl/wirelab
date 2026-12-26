"""Check that tests/library/client_rules.py rejects a client with one rule broken.

Each altered build must fail the named case. Pass library names to run only those. Rattle is
built with rustc, so its runs carry no native verdict."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import client_rules

IGNORE = shutil.ignore_patterns("bin", "obj", ".blood", "bazel-*", "client")
RUSTC = ["rustc", "--edition=2024", "-A", "warnings"]
# What to copy, the build steps with their folders, and the client to run.
BUILDS = {
    "csharp": (("src/csharp", "examples/client/csharp"),
               [("examples/client/csharp", ["dotnet", "build", "-c", "Release", "-v", "q", "--disable-build-servers"])],
               ["dotnet", "examples/client/csharp/bin/Release/net11.0/ClientExample.dll"]),
    "blood": (("src/blood", "examples/client/blood"),
              [("examples/client/blood", ["blood", "build", "-o", "client"])], ["examples/client/blood/client"]),
    "rust": (("src/rattle/src", "src/rattle/examples"),
             [("src/rattle", [*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"]),
              ("src/rattle", [*RUSTC, "--extern", "http11=libhttp11.rlib", "examples/client_example.rs", "-o", "client"])],
             ["src/rattle/client"]),
}
CS, BL, RS = "src/csharp/", "src/blood/", "src/rattle/src/"
# The change, the case that must fail, then (file, old, new) for each library.
CHANGES = [
    ("send HTTP/1.0", "requests in order on one connection",
     (CS + "ClientWire.cs", 'output.Append(" HTTP/1.1\\r\\n"u8);', 'output.Append(" HTTP/1.0\\r\\n"u8);'),
     (BL + "connection.blood", 'tx.push_str(" HTTP/1.1")', 'tx.push_str(" HTTP/1.0")'),
     (RS + "connection.rs", 'head.extend_from_slice(b" HTTP/1.1\\r\\n");', 'head.extend_from_slice(b" HTTP/1.0\\r\\n");')),
    ("leave the final CR LF out of the length", "a body that ends in CR LF",
     (CS + "ClientWire.cs", "output.Number(length);", "output.Number(length > 1 ? length - 2 : length);"),
     (BL + "connection.blood", "else if sized { tx", "else if sized { if size > 1 { size -= 2 }\n        tx"),
     (RS + "connection.rs", "n.to_string()", "(if n > 1 { n - 2 } else { n }).to_string()")),
    ("send no length with an empty PUT", "a PUT with no content",
     (CS + "ClientWire.cs", 'method is "POST" or "PUT" or "PATCH"', 'method is "POST" or "PATCH"'),
     (BL + "connection.blood", 'method == "POST" || method == "PUT"', 'method == "POST"'),
     (RS + "connection.rs", '"POST" | "PUT" | "PATCH"', '"POST" | "PATCH"')),
    ("send a length with an empty DELETE", "a DELETE with no content",
     (CS + "ClientWire.cs", 'method is "POST" or "PUT" or "PATCH"', 'method is "POST" or "PUT" or "PATCH" or "DELETE"'),
     (BL + "connection.blood", 'method == "POST" || method == "PUT"', 'method == "POST" || method == "DELETE" || method == "PUT"'),
     (RS + "connection.rs", '"POST" | "PUT" | "PATCH"', '"POST" | "PUT" | "PATCH" | "DELETE"')),
    ("send / for *", "OPTIONS for the whole server",
     (CS + "ClientWire.cs", "if (!star || destination == null) output.AsciiText(path);",
      'if (!star || destination == null) output.AsciiText(star ? "/" : path);'),
     (BL + "connection.blood", "} else { tx.push_str(path) }", '} else if path == "*" { tx.push_str("/") } else { tx.push_str(path) }'),
     (RS + "connection.rs", '(1, None) => ("", "", path, authority)', '(1, None) => ("", "", if path == "*" { "/" } else { path }, authority)')),
    ("wait for a 100 without asking for it", "100-continue with content",
     (CS + "ClientWire.cs", 'if (request.ExpectContinue) output.Append("Expect: 100-continue\\r\\n"u8);', ""),
     (BL + "connection.blood", 'if req.expect_continue { tx.push_str("Expect: 100-continue\\r\\n") }', ""),
     (RS + "connection.rs", 'Response::append_field(&mut head, "Expect", b"100-continue", 0)?;', "")),
    ("require a reason phrase", "a reason phrase that says something else",
     (CS + "StartLine.cs", "s.Length<13", "s.Length<14"),
     (BL + "head.blood", "d.len < 13", "d.len < 14"),
     (RS + "message.rs", "second.len() != 3", "second.len() != 3 || last.is_empty()")),
    ("drop a folded line", "a folded field in a reply",
     (CS + "Response.cs", "if (line.Length == 0) break;", "if (line.Length == 0) break;\n            if (line.Span[0] is 32 or 9) continue;"),
     (BL + "head.blood", "priv fn reply_field(d: [u8], mut msg: Incoming, mut digits: std.bytes.Bytes) -> bool {",
      "priv fn reply_field(d: [u8], mut msg: Incoming, mut digits: std.bytes.Bytes) -> bool {\n    if whitespace(d[0]) { return true }"),
     (RS + "message.rs", "        if result.len() >= MAX_FIELDS {", "        if raw[0] == b' ' || raw[0] == 9 { continue; }\n        if result.len() >= MAX_FIELDS {")),
    ("drop a folded trailer line", "a folded trailer in a reply",
     (CS + "Trailers.cs", "if (line.Length==0) return pending.ToArray();",
      "if (line.Length==0) return pending.ToArray();\n            if (line.Span[0] is 32 or 9) continue;"),
     (BL + "request.blood", "(policy: P, d: [u8], mut req: Incoming, trailer: bool) -> u16 {",
      "(policy: P, d: [u8], mut req: Incoming, trailer: bool) -> u16 {\n    if trailer && whitespace(d[0]) { return 0 }"),
     (RS + "message.rs", "        if result.len() >= MAX_FIELDS {", "        if raw[0] == b' ' || raw[0] == 9 { continue; }\n        if result.len() >= MAX_FIELDS {")),
    ("take the last of two lengths", "an invalid length in a reply",
     (CS + "Response.cs", "if (length != null && canonical != length) throw new InvalidDataException();", ""),
     (BL + "head.blood", "if !std.bytes.eq(digits.view_of(), d[lo..stop]) { return false }", "digits = std.bytes.Bytes.new()\n            digits.push_bytes(d[lo..stop])"),
     (RS + "message.rs", "if digits != old { return None; }", "let _ = old;")),
]


def attempt(library, change=None):
    """The failing cases of one build. An altered file must hold the original text once."""
    parts, steps, command = BUILDS[library]
    with tempfile.TemporaryDirectory(prefix="client-rules-") as tmp:
        work = Path(tmp)
        for part in parts:
            shutil.copytree(ROOT / part, work / part, ignore=IGNORE)
        shutil.copyfile(ROOT / "global.json", work / "global.json")
        (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/client/blood"] }\n')
        if change:
            path, old, new = change
            text = (work / path).read_text()
            assert text.count(old) == 1, f"{path}: {old!r} is there {text.count(old)} times"
            (work / path).write_text(text.replace(old, new))
        for folder, step in steps:
            done = subprocess.run(step, cwd=work / folder, text=True, capture_output=True, timeout=300)
            if done.returncode:
                raise RuntimeError(f"{library} build: {done.stdout[-1500:]}{done.stderr[-1500:]}")
        return client_rules.failures([*command[:-1], str(work / command[-1])])


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    client_rules.TIMEOUT = 5  # An altered client often waits for bytes that never come.
    libraries = sys.argv[1:] or list(BUILDS)
    covered = {case for _, case, *_ in CHANGES}
    names = {case[0] for case in client_rules.CASES}
    assert covered == names, f"cases with no altered build: {names ^ covered}"
    with ThreadPoolExecutor(2) as pool:
        for library in libraries:
            column = 2 + list(BUILDS).index(library)
            clean = pool.submit(attempt, library)
            altered = [(change[0], change[1], pool.submit(attempt, library, change[column])) for change in CHANGES]
            assert not clean.result(), f"{library} unaltered: {clean.result()}"
            print(library, "unaltered build passed", flush=True)
            for what, case, future in altered:
                hits = [line for line in future.result() if line.startswith(case + ": ")]
                assert hits, f"{library}: no failure of {case!r} for {what!r}, only {future.result()}"
                print(f"{library} caught, {what}: {hits[0][:150]}", flush=True)


if __name__ == "__main__":
    main()
