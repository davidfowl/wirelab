"""Check that client_tls.py and client_hosts_tls.py in tests/library reject a client that breaks a rule of spec/TLS.md.

    python3 evidence/check-client-tls.py [csharp|rust|blood|sslstream|rattle...]

Each change is made in a copy of a client or of the Rust library below it, and must fail the
named case. It needs cargo and takes about four minutes. The Rattle copies are built with rustc."""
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
from tests.library import client_hosts, client_hosts_tls, client_pool, client_tls

FOLDERS, STEPS, COMMAND = importlib.import_module("evidence.check-client-pool").BUILDS["csharp"]
SYSTEM = "src/csharp/SystemTls.cs"
SHARP, CONNECTION, RUST = "src/csharp/ClientTls.cs", "src/csharp/ClientConnection.cs", "src/tls/src/lib.rs"
# What is broken, the case that must fail, the file, its text and the altered text. A case that
# is text names cases of conformance/tls. The others are functions of client_tls.py.
HOSTS = "src/csharp/ClientHosts.cs"
BLOOD_FOLDERS = ("src/blood", "src/tls", "tests/library/blood", "tests/library/tls/blood")


def of_pool(case):
    return lambda command, how: how == "tls" and case(command)


def of_hosts(name):
    """One case of client_hosts_tls.py."""
    item, = [item for item in client_hosts_tls.client_hosts.CASES + client_hosts_tls.CASES if item[0] == name]

    def case(command, how):
        if how == "tls" and (found := client_hosts.attempt(command, item, client_hosts_tls.Bench)):
            raise AssertionError(found)
    return case


HOST_NAMES, HOST_CHECK, HOST_AGAIN = map(of_hosts, ("the client names the host and checks its certificate", "a certificate for other hosts only", "a connection is used again for its host only"))
HOST_SESSIONS = [of_hosts(f"sessions belong to one host, {version.name}") for version in client_tls.VERSIONS]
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
    ("check every host for the same name", HOST_CHECK, HOSTS, "await plain(cancellation), host, cancellation)", "await plain(cancellation), \"a.test\", cancellation)"),
    ("take 80 for the usual port", HOST_AGAIN, HOSTS, "tls == null ? 80 : 443", "80"),
]
# The same client on SslStream.
SYSTEM_CHANGES = [
    ("take a cut for the end", client_tls.cut_reply, SYSTEM, "if (count == 0 && below.Ended)", "if (count < 0)"),
    ("end without a close message", client_tls.says_goodbye, SYSTEM, "await tls.ShutdownAsync().WaitAsync(CloseTimeout);", "await Task.Yield();"),
    ("ignore part of a record", client_tls.idle_bytes, SYSTEM, " && head == 0 && left == 0;", ";"),
    ("look only for a part of a record", client_tls.idle_bytes, SYSTEM, "return below.Quiet && !watch.IsCompleted &&", "return (below.Quiet || watch.IsCompleted) &&"),
    ("leave a failed connection open", client_tls.idle_bytes, SYSTEM, "        catch (Exception) { }\n        try { await tls", "        catch (IOException) { }\n        try { await tls"),
    ("miss the limit of an exchange", of_pool(client_pool.mute), SYSTEM, "cancellationToken.CanBeCanceled ? cancellationToken : resumed", "cancellationToken"),
    ("take a name that is only in the subject", "subject", SYSTEM, "leaf.MatchesHostname(host, allowCommonName: false)", "leaf.MatchesHostname(host)"),
    ("take a short key", "1024", SYSTEM, "key is not { KeySize: < 2048 }", "key is not { KeySize: < 512 }"),
    ("offer no protocol", "HTTP/2", SYSTEM, "[SslApplicationProtocol.Http11]", "[SslApplicationProtocol.Http2, SslApplicationProtocol.Http11]"),
    # Resuming is not caught here: with suites of our own SslStream does not do it on Linux.
    ("take any trusted certificate", HOST_CHECK, SYSTEM, "errors == SslPolicyErrors.None && Fits(host, certificate, chain)", "(errors & SslPolicyErrors.RemoteCertificateChainErrors) == 0"),
    ("have no fallback", client_tls.without_library, SHARP, "catch (DllNotFoundException) { }", "catch (EntryPointNotFoundException) { }"),
]
RUST_CHANGES = [
    ("only TLS 1.3", "only TLS 1.2", RUST, "&[&rustls::version::TLS13, &rustls::version::TLS12]", "&[&rustls::version::TLS13]"),
    ("offer HTTP/2", "HTTP/2", RUST, 'vec![b"http/1.1".to_vec()]', 'vec![b"h2".to_vec(), b"http/1.1".to_vec()]'),
    ("ignore part of a record", client_tls.idle_bytes, RUST, "c.records.between() && ", ""),
    ("ignore content on an idle connection", client_tls.idle_bytes, RUST, " && c.read(&mut one) == MORE", " && c.read(&mut one) != 99"),
    ("ignore a record that was changed", client_tls.changed, RUST, "                return self.fail(error);\n            }\n        }\n        let taken", "                let _ = error;\n            }\n        }\n        let taken"),
    ("never resume", client_tls.tickets, RUST, "(since.elapsed() < TICKET_LIFE).then_some(value)", "(since.elapsed() > TICKET_LIFE).then_some(value)"),
    ("never resume TLS 1.2", client_tls.tickets, RUST, "since.elapsed() < TICKET_LIFE).map", "since.elapsed() > TICKET_LIFE).map"),
    ("offer a session of another host", HOST_SESSIONS[1], RUST, "hosts.all.get_mut(&name.to_owned())?", "hosts.all.values_mut().find(|kept| !kept.tls13.is_empty())?"),
    ("the same with TLS 1.2", HOST_SESSIONS[0], RUST, "hosts.all.get_mut(&name.to_owned())?", "hosts.all.values_mut().find(|kept| kept.tls12.is_some())?"),
    # One store for all clients is not caught, because rustls also refuses a session whose client
    # had another verifier. client_tls.apart shows that the two together hold.
]


BLOOD, CLIENT, ASYNC = "src/tls/blood/tls.blood", "src/blood/connection.blood", "src/blood/async_pool.blood"
MANY, HOST_BARE = "src/blood/client_hosts.blood", of_hosts("a program that has no layer for TLS sends nothing")
HOST_NAME = '        name.push_str(names.take(fd) ?? "")\n'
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
    ("check every host for the same name", HOST_CHECK, BLOOD, HOST_NAME, '        let _ = names.take(fd)\n        name.push_str("a.test")\n'),
    ("take 80 for the usual port", HOST_AGAIN, MANY, "if secure { 443 } else { 80 }", "if secure { 80 } else { 80 }"),
    ("send to many hosts without a layer", HOST_BARE, MANY, "    if secure is .Some(_) { all.each.client.secure = true }\n", ""),
]
# For the pool without a thread for each request.
ASYNC_CHANGES = [
    ("look only for content on an idle connection", client_tls.idle_bytes, ASYNC, " && !half_record(options, engine.seats.view_linear()[index].peer)", ""),
    ("wait for an event that never comes", client_tls.cut_reply, ASYNC, "ended || core.options.client.secure)", "ended)"),
    ("send to many hosts without a layer", HOST_BARE, ASYNC, "    if secure is .Some(_) { each.client.secure = true }\n", ""),
    ("send content twice", of_pool(client_pool.large), BLOOD, "    place.all[at].owed = taken\n", ""),
]


RATTLE, HANDOFF = "src/rattle/tls/src/lib.rs", "src/rattle/src/client_handoff.rs"
RATTLE_CHANGES = [
    ("take a cut for the end", client_tls.cut_reply, RATTLE, "            self.fetch(left)?;\n", "            if let Err(error) = self.fetch(left) { return if error.kind() == io::ErrorKind::UnexpectedEof { Ok(0) } else { Err(error) }; }\n"),
    ("end without a close message", client_tls.says_goodbye, RATTLE, "        ffi::close(&mut self.session().tls);\n", ""),
    ("do not look at an idle connection", client_tls.idle_bytes, RATTLE, "Ok(!self.shared.at_once(|| self.shared.still())?)", "{ let _ = self.shared.at_once(|| self.shared.still()); Ok(false) }"),
    ("look only at the socket", client_tls.with_reply, RATTLE, "return Ok(session.held.is_empty() && ffi::quiet(&mut session.tls));", "let _ = &mut session; return Ok(true);"),
    ("take new keys for a reply", client_tls.key_update, RATTLE, "                    seen += count;\n", "                    seen += count; if seen != 0 { return Ok(false); }\n"),
    ("let a handshake wait without end", "silence", RATTLE, "1 => it.fetch(limit.saturating_sub(start.elapsed()))?", "1 => it.fetch(Duration::from_secs(60))?"),
    ("do not say why it refuses", client_tls.refusal, RATTLE, "        ffi::close(&mut self.session().tls);\n        self.push_soon();\n", ""),
    ("send content twice", client_tls.offered, RATTLE, "if waits(&error) { sending.owed = taken; }", ""),
    ("check every host for the same name", HOST_CHECK, RATTLE, "tls.over_to(&host,", 'tls.over_to(if host.is_empty() { &host } else { "a.test" },'),
    ("take 80 for the usual port", HOST_AGAIN, RATTLE, ".default_port(443)", ".default_port(80)"),
    ("drop what a proxy added to its answer", client_tls.early, HANDOFF, "        if !self.reader.buffer().is_empty() { return Err(io::ErrorKind::InvalidData.into()); }\n", ""),
]
LAYER, POOL = "src/rattle/src/client_layer.rs", "src/rattle/src/async_pool.rs"
# For the pool without a thread for each request.
RATTLE_ASYNC_CHANGES = [
    ("do not look at an idle connection", client_tls.idle_bytes, LAYER, "matches!(socket.quiet(), Ok(true))", "{ let _ = socket.quiet(); true }"),
    ("wait for an event that never comes", client_tls.cut_reply, POOL, "link.wire.plain() && count < scratch.len()", "count < scratch.len()"),
    ("take a cut for the end", client_tls.cut_reply, RATTLE, "        self.0.fetch(&mut [0; RECORD])?;\n", "        if let Err(error) = self.0.fetch(&mut [0; RECORD]) { return if error.kind() == io::ErrorKind::UnexpectedEof { Ok(0) } else { Err(error) }; }\n"),
    ("end without a close message", client_tls.says_goodbye, RATTLE, "impl Drop for TlsSocket {\n    fn drop(&mut self) { self.0.goodbye(); }", "impl Drop for TlsSocket {\n    fn drop(&mut self) {}"),
    ("take new keys for a reply", client_tls.key_update, RATTLE, "                    seen += count;\n", "                    seen += count; if seen != 0 { return Ok(false); }\n"),
    ("send content twice", of_pool(client_pool.large), RATTLE, "if waits(&error) { sending.owed = taken; }", ""),
    # The server is silent here. One that refuses can answer within the first step, and then the change does nothing.
    ("send before the handshake", client_tls.mute, POOL, "let state = layered.shake()?;", "let _ = layered.shake()?; let state = LayerState::Open;"),
    ("let a handshake wait without end", client_tls.mute, POOL, "return if due(dial.opening.wake(), now) {", "return if due(None, now) {"),
    ("check every host for the same name", HOST_CHECK, POOL, "layer.start(&origin.host, socket)", 'layer.start("a.test", socket)'),
    ("take 80 for the usual port", HOST_AGAIN, RATTLE, "options, 443, Box::new(self)", "options, 80, Box::new(self)"),
]
RUSTC = ["rustc", "--edition=2024", "-A", "dead_code", "-A", "deprecated", "-A", "unused_imports", "-O", "-L", "."]
RLIB = [*RUSTC, "--crate-type", "rlib", "--crate-name"]
RATTLE_STEPS = [
    ("src/rattle", [*RLIB, "http11", "src/lib.rs"]),
    ("src/rattle", [*RLIB, "http11_tls_safe", "tls/safe.rs", "-L", "native=tls", "-l", "static=http11_tls_only"]),
    ("src/rattle", [*RLIB, "http11_tls", "tls/src/lib.rs", "--extern", "http11=libhttp11.rlib", "--extern", "http11_tls_safe=libhttp11_tls_safe.rlib"]),
    ("src/rattle", [*RUSTC, "checks/tls.rs", "--extern", "http11=libhttp11.rlib", "--extern", "http11_tls=libhttp11_tls.rlib", "-o", "adapter"]),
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


def run(changes, certificates, blood=False, variant=""):
    rattle = changes is RATTLE_CHANGES or changes is RATTLE_ASYNC_CHANGES
    missed = 0
    with tempfile.TemporaryDirectory(prefix="tls.") as folder:
        copy = Path(folder)
        for part in ("src/rattle",) if rattle else BLOOD_FOLDERS if blood else (*FOLDERS, "src/tls"):
            shutil.copytree(ROOT / part, copy / part, symlinks=True, ignore=shutil.ignore_patterns("bazel-*", "target", "obj", "bin", ".blood", "checks" if blood else "target"))
        shutil.copy(ROOT / "global.json", copy)
        if not rattle:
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
        elif rattle:
            command, steps = [str(copy / "src/rattle/adapter")], RATTLE_STEPS
            if changes is RATTLE_ASYNC_CHANGES:
                command.append("--async")
        elif variant:
            command = ["env", "HTTP11_SSLSTREAM=1", *command]
        # Its own folder, so that the library in the checkout stays the unaltered one.
        target = ROOT / "src/tls/target/altered"

        def step(where, args, **env):
            result = subprocess.run(args, cwd=copy / where, capture_output=True, text=True, env=os.environ | env)
            if result.returncode:
                raise SystemExit(result.stdout[-3000:] + result.stderr[-3000:])

        def build(rust, first=0):
            if rust:
                step("src/tls", ["cargo", "build", "--release", "--quiet"], CARGO_TARGET_DIR=str(target))
                shutil.copy(target / "release/libhttp11_tls.so", copy / Path(COMMAND[1]).parent)
            else:
                for where, args in steps[first:]:
                    step(where, args)

        build(False)
        for case in dict.fromkeys(change[1] for change in changes):
            if found := fails(command, case, certificates):
                raise SystemExit(f"fails unaltered: {found}")
        last = ""
        for label, case, path, old, new in changes:
            file = copy / path
            text = file.read_text()
            if text.count(old) != 1:
                raise SystemExit(f"The code moved: {label}, {text.count(old)} times")
            file.write_text(text.replace(old, new))
            # The two crates below Rattle's TLS stay as they are, unless the last change was in one.
            build(path == RUST, 2 if path == RATTLE == last else 0)
            last = path
            file.write_text(text)
            found = fails(command, case, certificates)
            missed += not found
            print(f"{label}: {'caught, ' + found[0][:110] if found else 'MISSED'}", flush=True)
    return missed


def main():
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
        certificates = make(folder)
        client_tls.prepare(certificates)
        client_hosts_tls.prepare(certificates / "hosts")
        half = (len(SHARP_CHANGES) + 1) // 2
        parts = {"csharp": [(SHARP_CHANGES[:half],), (SHARP_CHANGES[half:],)], "rust": [(RUST_CHANGES,)],
                 "blood": [(BLOOD_CHANGES, True), (ASYNC_CHANGES, True)],
                 "rattle": [(RATTLE_CHANGES,), (RATTLE_ASYNC_CHANGES,)],
                 "sslstream": [(SYSTEM_CHANGES[:6], False, "sslstream"), (SYSTEM_CHANGES[6:-1], False, "sslstream"), (SYSTEM_CHANGES[-1:],)]}
        wanted = [part for name in sys.argv[1:] or parts for part in parts[name]]
        missed = sum(pool.map(lambda part: run(part[0], certificates, *part[1:]), wanted))
    raise SystemExit(f"{missed} changes were missed" if missed else 0)


if __name__ == "__main__":
    main()
