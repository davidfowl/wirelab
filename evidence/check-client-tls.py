"""Check that tests/library/client_tls.py rejects a client that breaks a rule of spec/TLS.md.

    python3 evidence/check-client-tls.py [csharp|rust|blood...]

Each change is made in a copy of a client or of the Rust library below it, and must fail the
named case. It needs cargo and takes about two minutes."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import importlib
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance.tls.certificates import make
from conformance.tls.run import check
from tests.library import client_pool, client_tls

FOLDERS, STEPS, COMMAND = importlib.import_module("evidence.check-client-pool").BUILDS["csharp"]
SHARP, CONNECTION, RUST = "src/csharp/ClientTls.cs", "src/csharp/ClientConnection.cs", "src/tls/src/lib.rs"
# What is broken, the case that must fail, the file, its text and the altered text. A case that
# is text names cases of conformance/tls. The others are functions of client_tls.py.
BLOOD_FOLDERS = ("src/blood", "src/tls", "tests/library/blood", "tests/library/tls/blood")
SHARP_CHANGES = [
    ("take a cut for the end", client_tls.cut_reply, SHARP, "            await FillAsync(cancellationToken);\n", "            try { await FillAsync(cancellationToken); }\n            catch (EndOfStreamException) { return 0; }\n"),
    ("the same, for the shared cases", "cut where", SHARP, "            await FillAsync(cancellationToken);\n", "            try { await FillAsync(cancellationToken); }\n            catch (EndOfStreamException) { return 0; }\n"),
    ("end without a close message", client_tls.says_goodbye, SHARP, "        lock (gate) connection.Finish();\n", ""),
    ("do not look at an idle connection", client_tls.idle_bytes, CONNECTION, ": !((TlsStream)transport).Quiet();", ": false;"),
    ("look only at the socket", client_tls.with_reply, SHARP, "lock (gate) return held == null && connection.Quiet;", "return true;"),
    ("take new keys for a reply", client_tls.key_update, SHARP, "if (count == 0) return false;", "if (count >= 0) return false;"),
    ("let a handshake wait without end", "silence", SHARP, "await stream.ShakeAsync(cancellationToken);", "await stream.ShakeAsync(default);"),
    ("do not say why it refuses", client_tls.refusal, SHARP, "        await TryFlushAsync();\n        try { await transport", "        try { await transport"),
    ("leave a refused connection open", client_tls.refusal, SHARP, "try { await (stream ?? transport).DisposeAsync(); }", "try { await Task.Yield(); }"),
]
RUST_CHANGES = [
    ("only TLS 1.3", "only TLS 1.2", RUST, "&[&rustls::version::TLS13, &rustls::version::TLS12]", "&[&rustls::version::TLS13]"),
    ("offer HTTP/2", "HTTP/2", RUST, 'vec![b"http/1.1".to_vec()]', 'vec![b"h2".to_vec(), b"http/1.1".to_vec()]'),
    ("ignore part of a record", client_tls.idle_bytes, RUST, "c.records.between() && ", ""),
    ("ignore content on an idle connection", client_tls.idle_bytes, RUST, " && c.read(&mut one) == MORE", " && c.read(&mut one) != 99"),
    ("ignore a record that was changed", client_tls.changed, RUST, "                return self.fail(error);\n            }\n        }\n        let taken", "                let _ = error;\n            }\n        }\n        let taken"),
    ("never resume", client_tls.tickets, RUST, "(since.elapsed() < TICKET_LIFE).then_some(value)", "(since.elapsed() > TICKET_LIFE).then_some(value)"),
    ("never resume TLS 1.2", client_tls.tickets, RUST, "since.elapsed() < TICKET_LIFE).map", "since.elapsed() > TICKET_LIFE).map"),
    # One store for all clients is not caught, because rustls also refuses a session whose client
    # had another verifier. client_tls.apart shows that the two together hold.
]


def of_pool(case):
    return lambda command, how: how == "tls" and case(command)


BLOOD, CLIENT, ASYNC = "src/tls/blood/tls.blood", "src/blood/connection.blood", "src/blood/async_pool.blood"
BLOOD_CHANGES = [
    ("take a cut for the end", client_tls.cut_reply, BLOOD, "                if got != 0 { return .Some(got) }\n                fail error\n", "                if error.kind is .WouldBlock { fail error }\n                return .Some(got)\n"),
    ("end without a close message", client_tls.says_goodbye, BLOOD, "    let _ = Library.close(place.all[at].tls)\n", ""),
    ("look only for content on an idle connection", client_tls.idle_bytes, CLIENT, " && !half_record(client.options, client.peer)", ""),
    ("stop looking after a ticket", of_pool(client_pool.refused), BLOOD, "if n == MORE && got != 0 && empty && place.all[at].kept.len() == 0 { return .Some(got) }", "if n == MORE && empty && place.all[at].kept.len() == 0 { if got != 0 { return .Some(got) } else { fail std.sys.io_of(std.os.EAGAIN, \"\") } }"),
    ("take a ticket for an answer to Expect", client_tls.silence, CLIENT, "!receive_or_silence(peer, mut state.rx, state.wait_until)?", "!(poll_before(peer, false, state.wait_until)?)"),
    ("send without a layer", client_tls.bare, CLIENT, "!options.secure || ", "true || "),
    ("let a handshake wait without end", "silence", BLOOD, "if now >= until || std.tasks", "if std.tasks"),
    ("do not say why it refuses", client_tls.refusal, BLOOD, "    flush_some(mut place, at, fd)\n    if n < 0", "    if n < 0"),
    ("leave a refused connection open", client_tls.refusal, BLOOD, "            std.sys.Net.close(move fd) ?? ()\n            fail error", "            let _ = std.os.into_raw(move fd)\n            fail error"),
]
# For the pool without a thread for each request.
ASYNC_CHANGES = [
    ("look only for content on an idle connection", client_tls.idle_bytes, ASYNC, " && !half_record(options, engine.seats.view_linear()[index].peer)", ""),
    ("wait for an event that never comes", client_tls.cut_reply, ASYNC, "ended || core.options.client.secure)", "ended)"),
    ("send content twice", of_pool(client_pool.large), BLOOD, "    place.all[at].owed = taken\n", ""),
]


def fails(command, case, folder):
    if isinstance(case, str):
        return [why for why in check([*command, "--tls"], only=case, folder=folder).values() if why][:1]
    for how in ("tls",) if command[-1] == "--async" else ("tls", "tunnel"):
        try:
            case(command, how)
        except Exception as error:
            return [f"{type(error).__name__}: {error}"]
    return []


def run(changes, certificates, blood=False):
    missed = 0
    with tempfile.TemporaryDirectory(prefix="tls.") as folder:
        copy = Path(folder)
        for part in (BLOOD_FOLDERS if blood else (*FOLDERS, "src/tls")):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("target", "obj", "bin", ".blood", "checks" if blood else "target"))
        shutil.copy(ROOT / "global.json", copy)
        library = "target/static/libhttp11_tls.a" if blood else "target/release/libhttp11_tls.so"
        (copy / "src/tls" / library).parent.mkdir(parents=True)
        shutil.copy(ROOT / "src/tls" / library, copy / "src/tls" / library)
        command, steps = [str(copy / part) if "/" in part else part for part in COMMAND], STEPS
        if blood:
            members = ", ".join(f'"{part}"' for part in BLOOD_FOLDERS)
            (copy / "workspace.blood").write_text(f"Workspace {{ members: [{members}] }}\n")
            command, steps = [str(copy / "tests/library/tls/blood/adapter")], [("tests/library/tls/blood", ["blood", "build", "-o", "adapter"])]
            if changes is ASYNC_CHANGES:
                command.append("--async")
        # Its own folder, so that the library in the checkout stays the unaltered one.
        target = ROOT / "src/tls/target/altered"

        def step(where, args, **env):
            result = subprocess.run(args, cwd=copy / where, capture_output=True, text=True, env=os.environ | env)
            if result.returncode:
                raise SystemExit(result.stdout[-3000:] + result.stderr[-3000:])

        def build(rust):
            if rust:
                step("src/tls", ["cargo", "build", "--release", "--quiet"], CARGO_TARGET_DIR=str(target))
                shutil.copy(target / "release/libhttp11_tls.so", copy / Path(COMMAND[1]).parent)
            else:
                for where, args in steps:
                    step(where, args)

        build(False)
        for case in dict.fromkeys(change[1] for change in changes):
            if found := fails(command, case, certificates):
                raise SystemExit(f"fails unaltered: {found}")
        for label, case, path, old, new in changes:
            file = copy / path
            text = file.read_text()
            if text.count(old) != 1:
                raise SystemExit(f"The code moved: {label}, {text.count(old)} times")
            file.write_text(text.replace(old, new))
            build(path == RUST)
            file.write_text(text)
            found = fails(command, case, certificates)
            missed += not found
            print(f"{label}: {'caught, ' + found[0][:110] if found else 'MISSED'}", flush=True)
    return missed


def main():
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(3) as pool:
        certificates = make(folder)
        client_tls.prepare(certificates)
        half = (len(SHARP_CHANGES) + 1) // 2
        parts = {"csharp": [(SHARP_CHANGES[:half],), (SHARP_CHANGES[half:],)], "rust": [(RUST_CHANGES,)],
                 "blood": [(BLOOD_CHANGES, True), (ASYNC_CHANGES, True)]}
        wanted = [part for name in sys.argv[1:] or parts for part in parts[name]]
        missed = sum(pool.map(lambda part: run(part[0], certificates, *part[1:]), wanted))
    raise SystemExit(f"{missed} changes were missed" if missed else 0)


if __name__ == "__main__":
    main()
