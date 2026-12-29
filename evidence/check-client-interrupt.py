"""Check that tests/library/client_interrupt.py rejects a client that handles an interruption badly.

Each change is made in a copy of one library and must fail in the named way. Pass library names
to run only those. Rattle is built with rustc, so its runs carry no native verdict."""
from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.library import client_interrupt

pools = importlib.import_module("evidence.check-client-pool")
CUT, LATE, OPEN = " 200'", ": took ", "the client left the connection open"
PLACE, TWICE, CANCEL = "no line, expected", ": sent ", "give up: took "
SAID = ": said '"


# Run only the interruption that can show the mistake.
EVENTS = {LATE: ["silence"], CANCEL: ["give up"]}


def known(library, what, sign):
    """A change that the pool's own check already makes."""
    path, changes = pools.CHANGES[library]
    (found,) = [change for change in changes if change[0] == what]
    return what, sign, path, *found[2:]


# What is broken, what the test must say, the file, its text and the altered text.
CHANGES = {
    "csharp": [
        ("accept a body that was cut", CUT, "src/csharp/Server.cs", "        if (pos == end) await Fill();\n        return (int)Math.Min(payloadLeft, end - pos);",
         "        if (pos == end)\n        {\n            try { await Fill(); }\n            catch (EndOfStreamException) { payloadEnd = []; return 0; }\n        }\n        return (int)Math.Min(payloadLeft, end - pos);"),
        ("accept trailers that were cut", CUT, "src/csharp/Server.cs", "                payloadEnd = await ReadTrailers();",
         "                try { payloadEnd = await ReadTrailers(); }\n                catch (EndOfStreamException) { payloadEnd = []; }"),
        ("wait too long", LATE, "src/csharp/ClientConnection.cs", "timeout.CancelAfter(Limit ?? options.ExchangeTimeout);", "timeout.CancelAfter(options.ExchangeTimeout * 4);"),
        ("leave the connection open", OPEN, "src/csharp/ClientConnection.cs", "? default : transport.DisposeAsync();", "? default : default(ValueTask);"),
        ("lose the place of a failed connection", PLACE, "src/csharp/ClientPool.cs", "        if (held != null) await CloseAsync(held);\n        Release(counted);",
         "        if (held != null) await CloseAsync(held);\n        else Release(counted);"),
        ("ignore the caller", CANCEL, "src/csharp/ClientConnection.cs", "using var caller = cancellationToken.UnsafeRegister(", "using var caller = CancellationToken.None.UnsafeRegister("),
        known("csharp", "send again after a failure", TWICE),
        ("notice too late that it sent something", SAID, "src/csharp/ClientConnection.cs", "            Offered = true;\n", ""),
        ("call an end a bad reply", SAID, "src/csharp/ClientConnection.cs", "InvalidDataException or Wire.Rejection =>", "InvalidDataException or EndOfStreamException =>"),
    ],
    "blood": [
        ("accept a body that was cut", CUT, "src/blood/server.blood", "receive(peer, mut rx, until)? == 0 { return 400 }", "receive(peer, mut rx, until)? == 0 { return 0 }"),
        ("wait too long", LATE, "src/blood/connection.blood", "let limit = deadline(ms)\n    let until", "let limit = deadline(ms * 4)\n    let until"),
        ("keep a connection that failed", OPEN, "src/blood/connection.blood", "    client.ready = false\n    client.used = true\n    let limit", "    client.used = true\n    let limit"),
        ("lose the place of a failed connection", PLACE, "src/blood/client_pool.blood", "ClientConnection.close(move client) ?? (); .None }", "ClientConnection.close(move client) ?? (); return }"),
        known("blood", "send again after a failure", TWICE),
        ("notice too late that it sent something", SAID, "src/blood/client_pool.blood", "let offered = client.used\n", "let offered = client.ready\n"),
        ("call an end a bad reply", SAID, "src/blood/connection.blood", "if msg.ready { state.fault = .Some(.Ended) }", "if msg.ready { state.fault = .Some(.BadReply) }"),
    ],
    "rust": [
        ("accept a body that was cut", CUT, "src/rattle/src/message.rs", "Mode::Fixed => forward(r, out, h.size)?,", "Mode::Fixed => { let _ = forward(r, out, h.size); }"),
        ("accept trailers that were cut", CUT, "src/rattle/src/message.rs", "return read_trailers(r, over);", "return read_trailers(r, over).or(Some(Vec::new()));"),
        ("wait too long", LATE, "src/rattle/src/connection.rs", "phase::Phase::new(reader, options.read_timeout);", "phase::Phase::new(reader, options.read_timeout * 4);"),
        ("leave the connection open", OPEN, "src/rattle/src/connection.rs", "_ => exchange(&mut reader, request, offset, &options, out)?,",
         "_ => match exchange(&mut reader, request, offset, &options, out) {\n                Ok(reply) => reply,\n                Err(error) => { std::mem::forget(reader); return Err(error); }\n            },"),
        ("lose the place of a failed connection", PLACE, "src/rattle/src/client_pool.rs", "            drop(held);\n        } else", "            drop(held);\n            return;\n        } else"),
        known("rust", "send again after a failure", TWICE),
        ("notice too late that it sent something", SAID, "src/rattle/src/client_pool.rs", "Err(error) if offered =>", "Err(error) if offered && open =>"),
        ("call an end a bad reply", SAID, "src/rattle/src/connection.rs", "if phase.ended {", "if false {"),
    ],
    "rust-async": [
        ("accept a reply that was cut", CUT, "src/rattle/src/async_pool.rs", "if !matches!(self.stage, Stage::Eof) { return None; }", "if matches!(self.stage, Stage::Head(_)) { return None; }"),
        ("wait too long", LATE, "src/rattle/src/async_pool.rs", "after(now, self.options.client.read_timeout)", "after(now, self.options.client.read_timeout * 4)"),
        ("leave the connection open", OPEN, "src/rattle/src/async_pool.rs", "        drop(link);\n", "        std::mem::forget(link);\n"),
        ("lose the place of a failed connection", PLACE, "src/rattle/src/async_pool.rs", "        self.vacant.push(index);\n        self.open -= 1;", "        self.vacant.push(index);"),
        known("rust-async", "keep the connection of a dropped request", OPEN),
        known("rust-async", "send again after a failure", TWICE),
        ("say that a request on its way was not sent", SAID, "src/rattle/src/async_pool.rs", "self.answer(work.job, Err(failed(local, error)))",
         "let early = work.sent < work.job.bytes.len() || work.reply.head.is_none(); self.answer(work.job, Err(if early { ClientPoolError::Unopened(error) } else { failed(local, error) }))"),
    ],
    "blood-async": [
        ("accept a reply that was cut", CUT, "src/blood/async_pool.blood", "if reply.stage != .Eof { return false }", "if reply.stage == .Head { return false }"),
        ("wait too long", LATE, "src/blood/async_pool.blood", "options.client)\n        set_deadline(mut engine, index, now + core.options.client.exchange_timeout_ms * 1000000)",
         "options.client)\n        set_deadline(mut engine, index, now + core.options.client.exchange_timeout_ms * 4000000)"),
        ("lose the place of a failed connection", PLACE, "src/blood/async_pool.blood", "    engine.vacant.push(index)\n    engine.open -= 1", "    engine.vacant.push(index)"),
        known("blood-async", "keep the connection of a dropped request", OPEN),
        known("blood-async", "send again after a failure", TWICE),
        ("say that a dropped request was not sent", SAID, "src/blood/async_pool.blood", "done(tag, .Failed { fault: .Cancelled, error: .None })", "done(tag, ClientPoolResult.Cancelled)"),
        ("call an end a bad reply", SAID, "src/blood/async_pool.blood", "if n == 0 { .Ended } else", "if n == 0 { .BadReply } else"),
    ],
}


def attempt(library, change=None):
    with pools.altered(library, [change[2:]] if change else []) as command:
        events = client_interrupt.EVENTS
        if change:
            events = ["give up"] if "dropped" in change[0] else EVENTS.get(change[1], ["end"])
        return client_interrupt.failures(command, library, events)[1]


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    with ThreadPoolExecutor(3) as pool:
        running = [(library, change, pool.submit(attempt, library, change))
                   for library in sys.argv[1:] or CHANGES for change in [None, *CHANGES[library]]]
        for library, change, future in running:
            found = future.result()
            if change is None:
                assert not found, f"{library} unaltered: {found[:3]}"
                print(library, "unaltered client passed", flush=True)
                continue
            seen = [line for line in found if change[1] in line]
            assert seen, f"{library}: a client made to {change[0]} is not caught: {found[:3]}"
            print(f"{library} caught, {change[0]}: {seen[0][:140]}", flush=True)


if __name__ == "__main__":
    main()
