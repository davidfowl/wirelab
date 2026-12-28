"""Check that tests/library/client_pool.py rejects a pool that breaks a promise of spec/CLIENT-POOL.md.

Each change is made in a copy of one library and must fail the named case. Pass library names
to run only those. Rattle is built with rustc, so its runs carry no native verdict."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import client_pool

RUSTC = ["rustc", "--edition=2024", "-A", "warnings"]
# What to copy, the build steps with their folders, and the adapter to run.
BUILDS = {
    "csharp": (("src/csharp", "tests/library/csharp"),
               [("tests/library/csharp", ["dotnet", "build", "-c", "Release", "-v", "q", "--disable-build-servers"])],
               ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"]),
    "blood": (("src/blood", "tests/library/blood"),
              [("tests/library/blood", ["blood", "build", "-o", "adapter"])], ["tests/library/blood/adapter"]),
    "rust": (("src/rattle/src", "src/rattle/checks", "src/rattle/examples"),
             [("src/rattle", [*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"]),
              ("src/rattle", [*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "adapter"])],
             ["src/rattle/adapter"]),
}
for name in ("rust", "blood"):
    BUILDS[f"{name}-async"] = (*BUILDS[name][:2], [*BUILDS[name][2], "--async"])
MAXIMUM, FULL, IDLE = "the maximum holds and nobody is forgotten", "a full pool gives up in time", "a connection idle too long is not used"
STALE, ONCE, RETIRED = "a connection that ended while idle", "no request is sent twice", "a retired connection makes room"
NEWEST, CLOSE = "the last used connection goes first", "close while a request waits"
FAIR, MUTE, REFUSED = "the first to wait goes first", "a peer that never answers", "a request the client refuses"
CLOSING, SPARE = "a closing connection keeps its place", "a closing spare keeps its place"
UNANSWERED = "an unanswered connection keeps its place while it closes"
DROPPED, EXTRA, ENDED = "a dropped request gives its place back", "bytes after a reply", "the end of an idle connection"
LARGE, REUSE = "large content both ways", "a connection is used again"
HANG_UP = "    // Close first, so that the place is free only afterwards.\n    hang_up(mut engine, index)\n"
RESEND = """    let job = std.mem.replace<AsyncJob>(mut engine.seats[index].job, AsyncJob { tag: 0, bytes: std.bytes.Bytes.new(), head_only: false, close: false, since: 0 })
    let late = error is .Some(_)
    hang_up(mut engine, index)
    if LATE { engine.waiting.push_front(move job); return }
"""
TIMER, WRAPPED, CANCEL = "a timer closes an idle connection", "a stream that hides its socket", "a cancelled request gives its place back"
# A pool that forgets such a connection fails only if its last read leaves bytes behind.
# With full-size turns that depends on the scheduler. With turns of 8 KiB something is
# always left, so this change is made to a pool with short turns, which must pass by itself.
FORGET = "forget a connection whose turn ended"
SHORT_TURNS = {"rust-async": ("const SCRATCH: usize = 64 * 1024;", "const SCRATCH: usize = 1024;"),
               "blood-async": ("priv const ASYNC_READS: u64 = 8", "priv const ASYNC_READS: u64 = 1")}
# Only C# has "keep a connection that cannot send". The other two clients refuse such a
# connection before a byte, so their pools replace it even with that check gone.
# What is broken, the case that must fail, the file, its text and the altered text.
CHANGES = {
    "csharp": ("src/csharp/ClientPool.cs", [
        ("open one too many", MAXIMUM, "if (places < options.MaxConnections)", "if (places <= options.MaxConnections)"),
        ("wait without a limit", FULL, "WaitAsync(options.WaitTimeout, cancellationToken)", "WaitAsync(cancellationToken)"),
        ("keep a connection that cannot send", RETIRED, "Checkable: true, Connection.CanSend: true }", "Checkable: true }"),
        ("take the oldest first", NEWEST, "var last = idle[^1];\n                idle.RemoveAt(idle.Count - 1);", "var last = idle[0];\n                idle.RemoveAt(0);"),
        ("never expire", IDLE, "Environment.TickCount64 - held.Since >= options.IdleTimeout.TotalMilliseconds", "held.Since < 0"),
        ("give up on a stale connection", STALE, "when (held.Connection.Unsent)", "when (held.Connection.Unsent && held.Since < 0)"),
        ("send again after a failure", ONCE, "when (held.Connection.Unsent)", "when (held.Answered)"),
        ("forget the waiting requests at close", CLOSE, "foreach (var waiter in waiters) waiter.SetException(Refusal());\n                waiters.Clear();", ""),
        ("send again after a timeout", MUTE, "catch (Exception) when (held.Connection.Unsent)", "catch (Exception error) when (held.Connection.Unsent || error is OperationCanceledException or TimeoutException)"),
        ("serve the last waiter first", FAIR, "waiters.First is not", "waiters.Last is not"),
        ("keep a connection that never answered", REFUSED, "Answered: true, ", ""),
        ("never run the timer", TIMER, "if (sweeping || idle.Count == 0) return;", "if (sweeping || idle.Count >= 0) return;"),
        ("reuse a stream that hides its socket", WRAPPED, "Checkable: true, ", ""),
        ("wait on after a cancellation", CANCEL, "WaitAsync(options.WaitTimeout, cancellationToken)", "WaitAsync(options.WaitTimeout)"),
        ("free a place before an expired connection closes", CLOSING, "await CloseAsync(held);\n            Release();", "Release();\n            await CloseAsync(held);"),
        ("free a place before a returned connection closes", UNANSWERED, "if (held != null) await CloseAsync(held);\n        Release();", "Release();\n        if (held != null) await CloseAsync(held);"),
    ]),
    "blood": ("src/blood/client_pool.blood", [
        ("open one too many", MAXIMUM, "if s.open < gate.options.max_connections {", "if s.open <= gate.options.max_connections {"),
        ("wait without a limit", FULL, "deadline(gate.options.wait_timeout_ms)", "deadline(60000)"),
        ("forget to wake the next request", MAXIMUM, "flag.with { ready => ready.notify_all() }\n", ""),
        ("take the oldest first", NEWEST, "let last = try s.idle.pop_linear()\n    if move last is .Ok(item)", "let last = s.idle.try_remove(0)\n    if move last is .Some(item)"),
        ("never expire", IDLE, "+ gate.options.idle_timeout_ms * 1000000", "+ gate.options.idle_timeout_ms * 1000000000"),
        ("give up on a stale connection", STALE, "if client_open(mut old) { break move old }", "if client_open(mut old) || true { break move old }"),
        ("send again after a failure", ONCE, "    let result = try ClientConnection.send(mut client, req)\n",
         "    let result = try ClientConnection.send(mut client, req)\n    if result is .Err(_) || result is .Ok(.None) {\n        return_slot(pool.gate, .Held { client: move client })\n        return ClientPool.send(pool, req)\n    }\n"),
        ("forget the waiting requests at close", CLOSE, "for i in 0..s.waiting.len_linear() { wake(s.waiting.view_linear()[i]) }", ""),
        ("send again after a timeout", MUTE, "    let result = try ClientConnection.send(mut client, req)\n",
         "    let result = try ClientConnection.send(mut client, req)\n    if result is .Err(_) || (client.used && result is .Ok(.None)) {\n        return_slot(pool.gate, .Held { client: move client })\n        return ClientPool.send(pool, req)\n    }\n"),
        ("serve the last waiter first", FAIR, "if s.waiting.view_linear()[i].slot is .Some(_) { continue }", "if i + 1 < s.waiting.len_linear() { continue }"),
        ("free a place before an expired connection closes", SPARE, "close_client(move item)\n        return_slot(gate, .Empty)", "return_slot(gate, .Empty)\n        close_client(move item)"),
        ("free a place before a stale connection closes", CLOSING, "                ClientConnection.close(move old) ?? ()\n", "                return_slot(pool.gate, .Empty)\n                ClientConnection.close(move old) ?? ()\n"),
        ("reuse a connection without a look after a refusal", REFUSED, "if client_open(mut old) { break move old }", "if client_open(mut old) || true { break move old }"),
    ]),
    "rust": ("src/rattle/src/client_pool.rs", [
        ("open one too many", MAXIMUM, "if state.open < limit {", "if state.open <= limit {"),
        ("wait without a limit", FULL, "if left.is_zero() {", "let left = left.max(Duration::from_secs(60)); if left.is_zero() {"),
        ("forget to wake the next request", MAXIMUM, "                if let Some(turn) = next { turn.notify_all(); }\n                return;", "                return;"),
        ("take the oldest first", NEWEST, "if let Some((held, _)) = state.idle.pop() {", "if let Some((held, _)) = (!state.idle.is_empty()).then(|| state.idle.remove(0)) {"),
        ("never expire", IDLE, "since.elapsed() >= self.options.idle_timeout", "since.elapsed() >= Duration::MAX"),
        ("give up on a stale connection", STALE, "if fresh || result.is_ok()", "if true || fresh || result.is_ok()"),
        ("send again after a failure", ONCE, " || held.offered.load(Ordering::Acquire) {", " {"),
        ("forget the waiting requests at close", CLOSE, "for (_, turn) in &state.waiting { turn.notify_all(); }", ""),
        ("send again after a timeout", MUTE, " || held.offered.load(Ordering::Acquire) {", " || !matches!(&result, Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut)) {"),
        ("serve the last waiter first", FAIR, "state.waiting.push(entry);", "state.waiting.insert(0, entry);"),
        ("keep a connection that never answered", REFUSED, "if held.answered && ", "if "),
        ("free a place before an expired connection closes", CLOSING, "drop(old);\n        state = self.state.lock().unwrap();\n        self.release(&mut state, count);",
         "state = self.state.lock().unwrap();\n        self.release(&mut state, count);\n        drop(state);\n        drop(old);\n        state = self.state.lock().unwrap();"),
        ("free a place before a returned connection closes", UNANSWERED, "drop(state);\n            drop(held);\n            state = pool.state.lock().unwrap();",
         "pool.release(&mut state, 1);\n            drop(state);\n            drop(held);\n            return;"),
    ]),
    "rust-async": ("src/rattle/src/async_pool.rs", [
        ("open one too many", MAXIMUM, "self.open >= self.options.max_connections { return; }", "self.open > self.options.max_connections { return; }"),
        ("wait without a limit", FULL, "due(after(job.since, self.options.max_wait), now)", "due(after(job.since, Duration::from_secs(60)), now)"),
        ("send without waking the thread", REUSE, "if asleep { let _", "if false { let _"),
        ("take the oldest first", NEWEST, "let reused = self.idle.pop();", "let reused = (!self.idle.is_empty()).then(|| self.idle.remove(0));"),
        ("never expire", TIMER, "is_some_and(|(_, since)| due(after(*since, self.options.idle_timeout), now))", "is_some_and(|_| false)"),
        ("keep an idle connection that ended", ENDED, "if events & (EPOLLIN | EPOLLRDHUP | EPOLLHUP | EPOLLERR) != 0\n                && !", "if false && !"),
        ("send again after a failure", ONCE, "if let Some(work) = work { self.answer(work.job, Err(ClientPoolError::Failed(error))); }",
         "if let Some(work) = work { if error.kind() == io::ErrorKind::TimedOut { self.answer(work.job, Err(ClientPoolError::Failed(error))); } else { self.waiting.push_front(work.job); } }"),
        ("send again after a timeout", MUTE, "if let Some(work) = work { self.answer(work.job, Err(ClientPoolError::Failed(error))); }",
         "if let Some(work) = work { if error.kind() != io::ErrorKind::TimedOut { self.answer(work.job, Err(ClientPoolError::Failed(error))); } else { self.waiting.push_front(work.job); } }"),
        ("forget the waiting requests at close", CLOSE, "for job in std::mem::take(&mut self.waiting) { self.answer(job, Err(ClientPoolError::Closed)); }", ""),
        ("serve the last waiter first", FAIR, "self.waiting.extend(jobs);", "for job in jobs { self.waiting.push_front(job); }"),
        ("send a request that was dropped", DROPPED, "self.waiting.retain(|job| !job.ticket.gone.load(Ordering::Acquire));", ""),
        ("keep the connection of a dropped request", DROPPED, "if lost { self.hang_up(index); }", ""),
        ("keep a connection that must close", RETIRED, "client_reuse(head.close || work.stopped,", "client_reuse(false,"),
        ("keep a connection with bytes left over", EXTRA, "work.reply.kept.len()) == 1", "0) == 1"),
        ("give up on an upload that has to wait", LARGE, "Err(error) if error.kind() == io::ErrorKind::WouldBlock => break,\n                Err(error) => work.write_error", "Err(error) => work.write_error"),
        (FORGET, LARGE, "self.again.push(token);", ""),
    ]),
    "blood-async": ("src/blood/async_pool.blood", [
        ("open one too many", MAXIMUM, "engine.open >= pool.options.max_connections", "engine.open > pool.options.max_connections"),
        ("wait without a limit", FULL, "if now < since + pool.options.wait_timeout_ms * 1000000 { break }", "if now < since + 60000000000 { break }"),
        ("send without waking the loop", REUSE, "    if asleep { wake_loop(pool) }\n    taken", "    taken"),
        ("take the oldest first", NEWEST, "engine.idle.try_pop()", "engine.idle.try_remove(0)"),
        ("never expire", TIMER, "while engine.idle.len() != 0 && now >=", "while false && now >="),
        ("keep an idle connection that ended", ENDED, "if !readable || async_quiet(engine, index) { return }", "if true || async_quiet(engine, index) { return }"),
        ("send again after a failure", ONCE, HANG_UP, RESEND.replace("LATE", "!late")),
        ("send again after a timeout", MUTE, HANG_UP, RESEND.replace("LATE", "late")),
        ("forget the waiting requests at close", CLOSE, "        async_abandon_waiting(mut engine, std.tasks.scope_cancelled(), done)\n", ""),
        ("serve the last waiter first", FAIR, ".Start(job) => engine.waiting.push_back(move job)", ".Start(job) => engine.waiting.push_front(move job)"),
        ("send a request that was dropped", DROPPED, "{ found = true } else { engine.waiting.push_back(move job) }", "{ found = true }\n        engine.waiting.push_back(move job)"),
        ("keep the connection of a dropped request", DROPPED, "        hang_up(mut engine, index)\n        done(tag, .Cancelled)", "        done(tag, .Cancelled)"),
        ("keep a connection that must close", RETIRED, "client_reuse(stopped || reply.msg.close,", "client_reuse(false,"),
        ("keep a connection with bytes left over", EXTRA, "reply.msg.close, reply.kept.len())", "reply.msg.close, 0)"),
        ("give up on an upload that has to wait", LARGE, "                if error.kind is .WouldBlock { break }\n", ""),
        (FORGET, LARGE, "            engine.again.push(engine.seats.view_linear()[index].turn * 4294967296 + index)\n", ""),
    ]),
}


@contextmanager
def altered(library, edits):
    """The adapter's command, built from a copy. Each edited file must hold the original text once."""
    parts, steps, command = BUILDS[library]
    with tempfile.TemporaryDirectory(prefix="client-pool-") as tmp:
        work = Path(tmp)
        for part in parts:
            shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns("bin", "obj", ".blood", "bazel-*", "adapter"))
        for part in [*ROOT.glob("Directory.*"), ROOT / "global.json"]:
            shutil.copy(part, work)
        (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
        for name, old, new in edits:
            path = work / name
            text = path.read_text()
            assert text.count(old) == 1, f"{library}: {old!r} is there {text.count(old)} times"
            path.write_text(text.replace(old, new))
        for folder, step in steps:
            done = subprocess.run(step, cwd=work / folder, text=True, capture_output=True, timeout=300)
            if done.returncode:
                raise RuntimeError(f"{library} build: {done.stdout[-1500:]}{done.stderr[-1500:]}")
        yield [str(work / part) if "/" in part else part for part in command]


def attempt(library, change=None, short=False):
    """The failing cases of one build."""
    cases = client_pool.own_cases(library)
    edits = [change[2:]] if change else []
    if short:
        edits.append(SHORT_TURNS[library])
    if edits:
        wanted = change[1] if change else LARGE
        cases = [case for case in cases if case[0] == wanted]
        assert cases, f"{library} has no case {wanted!r}"
    with altered(library, [(CHANGES[library][0], *edit) for edit in edits]) as command:
        return client_pool.failures(command, cases)


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    with ThreadPoolExecutor(2) as pool:
        for library in sys.argv[1:] or CHANGES:
            clean = pool.submit(attempt, library)
            short = pool.submit(attempt, library, short=True) if library in SHORT_TURNS else None
            altered = [(change, pool.submit(attempt, library, change, change[0] == FORGET)) for change in CHANGES[library][1]]
            assert not clean.result(), f"{library} unaltered: {clean.result()}"
            print(library, "unaltered pool passed", flush=True)
            if short:
                assert not short.result(), f"{library} with short turns: {short.result()}"
                print(library, "pool with short turns passed", flush=True)
            for (what, name, *_), future in altered:
                assert future.result(), f"{library}: {name!r} accepts a pool made to {what}"
                print(f"{library} caught, {what}: {future.result()[0][:150]}", flush=True)


if __name__ == "__main__":
    main()
