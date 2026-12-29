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
STREAMS, HELD, SINK = "content of every framing in a stream", "a download keeps its place to the end", "a destination that fails"
SOURCE, UNTOUCHED = "a source that fails", "a source is read only on a good connection"
LATER, LATE, LEFT = "a caller that answers later", "a caller that waits too long", "a download dropped while its caller waits"
PROMPT = "content arrives promptly"
MEMORY, STOPPED = "large streams in little memory", "a download given up in the middle"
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
        ("free a place before an expired connection closes", CLOSING, "await CloseAsync(held);\n            Release(true);", "Release(true);\n            await CloseAsync(held);"),
        ("free a place before a returned connection closes", UNANSWERED, "if (held != null) await CloseAsync(held);\n        Release(counted);", "Release(counted);\n        if (held != null) await CloseAsync(held);"),
        ("free the place before the content was read", HELD, "if (first == null) start = Environment.TickCount64;", "if (destination != null) Release(true);\n                if (first == null) start = Environment.TickCount64;"),
        ("wait on for a stopped download", STOPPED, "DownloadAsync(request, destination, cancellationToken);", "DownloadAsync(request, destination);"),
        ("hide a failed destination", SINK, "DownloadAsync(request, destination, cancellationToken);", "DownloadAsync(request, new MemoryStream(), cancellationToken);"),
        ("read the source before there is a connection", UNTOUCHED, "                if (held == null)\n", "                if (request.Upload is { } it) await it.Source.ReadExactlyAsync(new byte[1]);\n                if (held == null)\n"),
        ("keep a whole download in memory", MEMORY, ": await held.Connection.DownloadAsync(request, destination, cancellationToken);",
         ": await held.Connection.SendAsync(request, cancellationToken);\n                    if (destination != null) await destination.WriteAsync(response.Body, cancellationToken);"),
    ]),
    "blood": ("src/blood/client_pool.blood", [
        ("open one too many", MAXIMUM, "if s.open < gate.options.max_connections {", "if s.open <= gate.options.max_connections {"),
        ("wait without a limit", FULL, "deadline(gate.options.wait_timeout_ms)", "deadline(60000)"),
        ("forget to wake the next request", MAXIMUM, "flag.with { ready => ready.notify_all() }\n", ""),
        ("take the oldest first", NEWEST, "let last = try s.idle.pop_linear()\n    if move last is .Ok(item)", "let last = s.idle.try_remove(0)\n    if move last is .Some(item)"),
        ("never expire", IDLE, "+ gate.options.idle_timeout_ms * 1000000", "+ gate.options.idle_timeout_ms * 1000000000"),
        ("give up on a stale connection", STALE, "if client_open(mut old) { break move old }", "if client_open(mut old) || true { break move old }"),
        ("send again after a failure", ONCE, "    let result = try client_send(mut client, req, source, read, names, finish, streaming, observe, interim, write)\n",
         "    let result = try client_send(mut client, req, source, read, names, finish, streaming, observe, interim, write)\n    if result is .Err(_) || result is .Ok(.None) {\n        ClientConnection.close(move client) ?? ()\n        match move open() {\n            .Ok(fresh) => client = move fresh,\n            .Err(error) => { give(.Empty); return .Unopened { error } },\n        }\n        result = try client_send(mut client, req, source, read, names, finish, streaming, observe, interim, write)\n    }\n"),
        ("forget the waiting requests at close", CLOSE, "for i in 0..s.waiting.len_linear() { wake(s.waiting.view_linear()[i]) }", ""),
        ("send again after a timeout", MUTE, "    let result = try client_send(mut client, req, source, read, names, finish, streaming, observe, interim, write)\n",
         "    let result = try client_send(mut client, req, source, read, names, finish, streaming, observe, interim, write)\n    if result is .Err(_) || (client.used && result is .Ok(.None)) {\n        ClientConnection.close(move client) ?? ()\n        match move open() {\n            .Ok(fresh) => client = move fresh,\n            .Err(error) => { give(.Empty); return .Unopened { error } },\n        }\n        result = try client_send(mut client, req, source, read, names, finish, streaming, observe, interim, write)\n    }\n"),
        ("serve the last waiter first", FAIR, "if s.waiting.view_linear()[i].slot is .Some(_) { continue }", "if i + 1 < s.waiting.len_linear() { continue }"),
        ("free a place before an expired connection closes", SPARE, "close_client(move item)\n        return_slot(gate, .Empty)", "return_slot(gate, .Empty)\n        close_client(move item)"),
        ("free a place before a stale connection closes", CLOSING, "                ClientConnection.close(move old) ?? ()\n", "                give(.Empty)\n                ClientConnection.close(move old) ?? ()\n"),
        ("reuse a connection without a look after a refusal", REFUSED, "if client_open(mut old) { break move old }", "if client_open(mut old) || true { break move old }"),
        ("free the place before the content was read", HELD, "    client.used = false\n", "    client.used = false\n    if streaming { give(.Empty) }\n"),
        ("hide a failed destination", SINK, "observe, interim, write)\n", "observe, interim, |data: [u8]| -> bool { let _ = write(data); true })\n"),
        ("forget the length of an upload", STREAMS, "pool_exchange(pool, req, .Some(Stream { length }), read", "pool_exchange(pool, req, .Some(Stream {}), read"),
        ("forget the trailers", STREAMS, "pool_exchange(pool, req, source, read, names, finish, true, true", "pool_exchange(pool, req, source, read, [], finish, true, true"),
    ]),
    "rust": ("src/rattle/src/client_pool.rs", [
        ("open one too many", MAXIMUM, "if state.open < limit {", "if state.open <= limit {"),
        ("wait without a limit", FULL, "if left.is_zero() {", "let left = left.max(Duration::from_secs(60)); if left.is_zero() {"),
        ("forget to wake the next request", MAXIMUM, "                if let Some(turn) = next { turn.notify_all(); }\n                // Someone", "                // Someone"),
        ("take the oldest first", NEWEST, "if let Some((held, _)) = state.idle.pop() {", "if let Some((held, _)) = (!state.idle.is_empty()).then(|| state.idle.remove(0)) {"),
        ("never expire", IDLE, "since.elapsed() >= self.options.idle_timeout", "since.elapsed() >= Duration::MAX"),
        ("give up on a stale connection", STALE, "if fresh || result.is_ok()", "if true || fresh || result.is_ok()"),
        ("send again after a failure", ONCE, " || offered {", " {"),
        ("forget the waiting requests at close", CLOSE, "for (_, turn) in &state.waiting { turn.notify_all(); }", ""),
        ("send again after a timeout", MUTE, " || offered {", " || !matches!(&result, Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut)) {"),
        ("serve the last waiter first", FAIR, "state.waiting.push(entry);", "state.waiting.insert(0, entry);"),
        ("keep a connection that never answered", REFUSED, "= held.answered && ", "= "),
        ("free a place before an expired connection closes", CLOSING, "        drop(old);\n        if let Some((hub, _)) = &self.hub { for _ in 0..count { hub.give(); } }\n        state = self.state.lock().unwrap();\n        self.release(&mut state, count);",
         "state = self.state.lock().unwrap();\n        self.release(&mut state, count);\n        drop(state);\n        drop(old);\n        state = self.state.lock().unwrap();"),
        ("free a place before a returned connection closes", UNANSWERED, "            drop(state);\n            drop(held);\n        } else",
         "            pool.release(&mut state, 1);\n            drop(state);\n            drop(held);\n            return;\n        } else"),
        ("free the place before the content was read", HELD, "held.offered.store(false, Ordering::Release);", "held.offered.store(false, Ordering::Release);\n            lease.pool.pool().release(&mut lease.pool.pool().state.lock().unwrap(), 1);"),
        ("hide a failed destination", SINK, "client.download(request, sink)", "client.download(request, &mut io::sink())"),
        ("take a failed source for its end", SOURCE, "|client| client.upload(request, lend(&mut upload), sink)",
         "|client| {\n            struct Quiet<'a>(&'a mut (dyn Read + Send));\n            impl Read for Quiet<'_> { fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { Ok(self.0.read(dst).unwrap_or(0)) } }\n            let it = lend(&mut upload);\n            client.upload(request, ClientUpload { source: &mut Quiet(it.source), length: it.length, trailers: it.trailers }, sink)\n        }"),
        ("forget the trailers", STREAMS, "Some(it) => Some(ClientTrailers { names: it.names, read: &mut *it.read }),", "Some(_) => None,"),
        ("forget the length of an upload", STREAMS, "length: upload.length, trailers", "length: None, trailers"),
        ("read the source before there is a connection", UNTOUCHED, "self.exchange(false, |client| client.upload(request, lend(&mut upload), sink))",
         "self.exchange(false, |client| {\n            let _ = upload.source.read(&mut [0]);\n            client.upload(request, lend(&mut upload), sink)\n        })"),
        ("keep a whole download in memory", MEMORY, "self.exchange(idempotent(request), |client| client.download(request, sink))",
         "self.exchange(idempotent(request), |client| { let mut all = Vec::new(); let reply = client.download(request, &mut all)?; sink.write_all(&all)?; Ok(reply) })"),
    ]),
    "rust-async": ("src/rattle/src/async_pool.rs", [
        ("open one too many", MAXIMUM, "self.open >= self.options.max_connections { return; }", "self.open > self.options.max_connections { return; }"),
        ("wait without a limit", FULL, "due(after(job.since, self.options.max_wait), now)", "due(after(job.since, Duration::from_secs(60)), now)"),
        ("send without waking the thread", REUSE, "if asleep { let _", "if false { let _"),
        ("take the oldest first", NEWEST, "let reused = self.idle.pop();", "let reused = (!self.idle.is_empty()).then(|| self.idle.remove(0));"),
        ("never expire", TIMER, "is_some_and(|(_, since)| due(after(*since, self.options.idle_timeout), now))", "is_some_and(|_| false)"),
        ("keep an idle connection that ended", ENDED, "if events & (EPOLLIN | EPOLLRDHUP | EPOLLHUP | EPOLLERR) != 0\n                && !", "if false && !"),
        ("send again after a failure", ONCE, "self.answer(work.job, Err(failed(local, error)));",
         "if error.kind() == io::ErrorKind::TimedOut { self.answer(work.job, Err(failed(local, error))); } else { self.waiting.push_front(work.job); }"),
        ("send again after a timeout", MUTE, "self.answer(work.job, Err(failed(local, error)));",
         "if error.kind() != io::ErrorKind::TimedOut { self.answer(work.job, Err(failed(local, error))); } else { self.waiting.push_front(work.job); }"),
        ("forget the waiting requests at close", CLOSE, "for job in std::mem::take(&mut self.waiting) { self.answer(job, Err(ClientPoolError::Closed)); }", ""),
        ("serve the last waiter first", FAIR, "self.waiting.extend(jobs);", "for job in jobs { self.waiting.push_front(job); }"),
        ("send a request that was dropped", DROPPED, "self.waiting.retain(|job| !job.ticket.gone.load(Ordering::Acquire));", ""),
        ("keep the connection of a dropped request", DROPPED, "if lost { self.hang_up(index); }", ""),
        ("keep a connection that must close", RETIRED, "client_reuse(head.close || work.stopped,", "client_reuse(false,"),
        ("keep a connection with bytes left over", EXTRA, "work.reply.kept.len()) == 1", "0) == 1"),
        ("give up on an upload that has to wait", LARGE, "Err(error) if error.kind() == io::ErrorKind::WouldBlock => break,\n                Err(error) => work.write_error", "Err(error) => work.write_error"),
        (FORGET, LARGE, "self.again.push(token);", ""),
        ("lose the call to resume", LATER, "if work.job.ticket.resumed.swap(false, Ordering::AcqRel) {", "if work.job.ticket.resumed.swap(false, Ordering::AcqRel) && work.sent == 0 {"),
        ("read on while the caller waits", LATER, "Err(error) if error.kind() == io::ErrorKind::WouldBlock => return Ok(false),", "Err(error) if error.kind() == io::ErrorKind::WouldBlock => return Ok(true),"),
        ("hide a failed destination", SINK, "return Ok(false),\n                Err(error) => return Err(error),", "return Ok(false),\n                Err(_) => break,"),
        ("deliver only with the next bytes", PROMPT, "Some(complete) => match work.deliver() {", "Some(complete) => match if complete { work.deliver() } else { Ok(true) } {"),
        ("hide a failed source", SOURCE, "other => break other?,", "Err(e) if e.kind() != io::ErrorKind::WouldBlock => break 0,\n                other => break other?,"),
        ("forget the content still to deliver", LATER, " || work.undelivered() { return; }", " { return; }"),
        ("count a pause as progress", LATE, "if due(deadline, now) { self.fail(", "if due(deadline, now) && work.job.streams.is_none() { self.fail("),
        ("keep a whole download in memory", MEMORY, "while self.reply.given < self.reply.body.len() {", "if !self.reply.complete() { return Ok(true); }\n        while self.reply.given < self.reply.body.len() {"),
        ("forget the length of an upload", STREAMS, "chunked: length.is_none(), left", "chunked: true, left"),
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
        ("keep the connection of a dropped request", DROPPED, "        hang_up(mut engine, index)\n        done(tag, .Failed { fault: .Cancelled, error: .None })", "        done(tag, .Failed { fault: .Cancelled, error: .None })"),
        ("keep a connection that must close", RETIRED, "client_reuse(stopped || reply.msg.close,", "client_reuse(false,"),
        ("keep a connection with bytes left over", EXTRA, "reply.msg.close, reply.kept.len())", "reply.msg.close, 0)"),
        ("give up on an upload that has to wait", LARGE, "                if error.kind is .WouldBlock { break }\n", ""),
        (FORGET, LARGE, "            engine.again.push(engine.seats.view_linear()[index].turn * 4294967296 + index)\n", ""),
        ("lose the call to resume", LATER, ".Resume(tag) => async_resume(mut engine, tag),", ".Resume(_) => {},"),
        ("read on while the caller waits", LATER, "engine.seats[index].sink_waits = flow == .Later", "engine.seats[index].sink_waits = false"),
        ("hide a failed source", SOURCE, "if flow == .Stop || n > window", "if n > window"),
        ("hide a failed destination", SINK, "if flow == .Stop { return async_fail(mut engine, index, .Local, .None, done) }\n            engine.seats[index].sink", "engine.seats[index].sink"),
        ("forget the content still to deliver", STREAMS, "!still_writing(seat) && !has_content(seat) }", "!still_writing(seat) }"),
        ("keep a whole download in memory", MEMORY, "{ seat.job.download && seat.reply.body.len() != 0 }", "{ seat.job.download && seat.reply.body.len() != 0 && (seat.reply.stage == .Done || seat.reply.stage == .Head) }"),
        ("take a source that waits for its end", LATER, "if flow == .Later { return .Later }", ""),
        ("forget the size of a chunk's frame", STREAMS, "        job.source.ended = job.source.left == 0\n", "        job.source.ended = false\n"),
    ]),
}


# The rules for a request that is sent again. See spec/CLIENT-POOL.md.
N, A, C, T = "what is never sent again", "an idempotent request is sent again if allowed", "a second try that cannot connect", "two tries share the time"
for library, more in {
    "csharp": [
        ("send any method again", N, 'request.Method is "GET" or', 'request.Method is "POST" or "GET" or'),
        ("send an upload again", N, " && request.Upload == null &&", " &&"),
        ("send again on a new connection", N, "options.SendIdempotentAgain && held.Answered &&", "options.SendIdempotentAgain &&"),
        ("send again after a part of a reply", N, "Heard: false, ", ""),
        ("send again as often as a connection ends", A, "when (first == null && MayRepeat(held, request)", 'when (options.SendIdempotentAgain && request.Method == "GET" && held.Connection.Failure == ClientFailureReason.Ended'),
        ("forget that the first try was sent", C, "catch (ClientException) when (first != null) { throw first; }", ""),
        ("give the second try its own time", T, "else held.Connection.Limit = Left(start);", ""),
    ],
    "blood": [
        ("send any method again", N, "&& idempotent(req.method) &&", "&&"),
        ("send an upload again", N, " && source is .None && idempotent", " && idempotent"),
        ("send again on a new connection", N, "!again && served && offered", "!again && offered"),
        ("send again after a part of a reply", N, "&& !client.heard &&", "&&"),
        ("send again as often as a connection ends", A, "!again && served && offered", "(served || again) && offered"),
        ("forget that the first try was sent", C, "return .Failed { fault: if std.tasks.scope_cancelled() { .Cancelled } else { .Ended }, error: .Some(error) }", "return .Unopened { error }"),
        ("give the second try its own time", T, "                    client.until = limit\n", ""),
    ],
    "rust": [
        ("send any method again", N, 'matches!(request.method, "GET" |', 'matches!(request.method, "POST" | "GET" |'),
        ("send an upload again", N, "self.exchange(false, |client| client.upload(", "self.exchange(idempotent(request), |client| client.upload("),
        ("send again on a new connection", N, "first.is_none() && !fresh && held.answered &&", "first.is_none() &&"),
        ("send again after a part of a reply", N, " && !held.heard.load(Ordering::Acquire) {", " {"),
        ("send again as often as a connection ends", A, "repeat && first.is_none() && !fresh && held.answered", "repeat && (first.is_some() || held.answered)"),
        ("forget that the first try was sent", C, "if first.is_some() { ClientPoolError::Failed", "if false { ClientPoolError::Failed"),
        ("give the second try its own time", T, "limit.saturating_sub(first.elapsed())", "limit.saturating_sub(first.elapsed() / 1000)"),
    ],
    "blood-async": [
        ("send any method again", N, 'let job = AsyncJob { tag, bytes: move bytes, head_only: req.method == "HEAD", close: req.close, since: std.sys.Clock.now(), repeat: pool.options.send_idempotent_again && idempotent(req.method) }', 'let job = AsyncJob { tag, bytes: move bytes, head_only: req.method == "HEAD", close: req.close, since: std.sys.Clock.now(), repeat: pool.options.send_idempotent_again }'),
        ("send an upload again", N, " && upload is .None && idempotent(req.method)", " && idempotent(req.method)"),
        ("send again on a new connection", N, "seat.job.repeat && seat.served && !seat.heard", "seat.job.repeat && !seat.heard"),
        ("send again after a part of a reply", N, "seat.served && !seat.heard &&", "seat.served &&"),
        ("send again as often as a connection ends", A, "seat.job.repeat && seat.served && !seat.heard", "(seat.job.until != NEVER || seat.job.repeat && seat.served) && !seat.heard"),
        ("forget that the first try was sent", C, "    if until != NEVER { return .Failed { fault, error: move error } }\n", ""),
        ("give the second try its own time", T, "        job.until = until\n", "        job.until = until + 5000000000\n"),
    ],
    "rust-async": [
        ("send any method again", N, "streams.source.is_none() && idempotent(request);", "streams.source.is_none();"),
        ("send an upload again", N, "self.again && streams.source.is_none() &&", "self.again &&"),
        ("send again on a new connection", N, "work.job.repeat && served &&", "work.job.repeat &&"),
        ("send again after a part of a reply", N, "served && !work.heard && !local", "served && !local"),
        ("send again as often as a connection ends", A, "work.job.repeat && served &&", "(work.job.until.is_some() || work.job.repeat && served) &&"),
        ("forget that the first try was sent", C, "let result = if job.until.is_some() {", "let result = if false {"),
        ("give the second try its own time", T, "work.job.until = work.deadline;", "work.job.until = after(Instant::now(), Duration::from_secs(9));"),
    ],
}.items():
    CHANGES[library][1].extend(more)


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
