"""Check that tests/library/client_connect.py rejects a client that breaks a rule of spec/CLIENT-CONNECT.md.

Each change is made in a copy of one library and must fail the named case. Pass library names
to run only those. Rattle is built with rustc, so its runs carry no native verdict."""
from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.library import client_connect

pools = importlib.import_module("evidence.check-client-pool")

SPARE = "the first address that answers"
LITERAL = "an IP address instead of a name"
SILENT = "an address that never answers"
HURRY = "a refusal beside a silent address"
LIMIT = "one limit for all addresses"
HANG = "a lookup that hangs"
NOWHERE = "a name without an address"
CHANGED = "a name whose address changes"
FAMILIES = "both families in turn"
LONG = "a very long answer"
INSIDE = "a name that points inside"
OWN = "a caller's own rule"
PUBLIC = "public addresses"
PLACES = "places after failures"
BESIDE = "a lookup beside another request"

CS, RS, BL = "src/csharp/ClientConnect.cs", "src/rattle/src/connect.rs", "src/blood/connect.blood"
RA, BA = "src/rattle/src/async_pool.rs", "src/blood/async_pool.blood"
# What the change does, the case that must fail, the file, and the text before and after.
CHANGES = {
    "csharp": [
        ("give no head start", SILENT, CS, "delay = Task.Delay(options.AttemptDelay, stop.Token);", "delay = Task.CompletedTask;"),
        ("keep the delay after a refusal", HURRY, CS, "                        delay = Task.CompletedTask;\n", ""),
        ("wait for a silent address", SILENT, CS, "Task.WhenAny(first, delay!)", "Task.WhenAny(first)"),
        ("forget the losers", SILENT, CS, "                stop.Cancel();\n", "                running.Clear();\n"),
        ("give each address the whole limit", LIMIT, CS, "running.Add(DialAsync(address, stop.Token));", "running.Add(DialAsync(address, default));"),
        ("wait for the lookup for ever", HANG, CS, "return lookup.WaitAsync(cancellation);", "return lookup;"),
        ("start a lookup for each connection", HANG, CS, "if (lookup is not { IsCompleted: false })", "if (true)"),
        ("keep the first answer", CHANGED, CS, "if (lookup is not { IsCompleted: false })", "if (lookup is null)"),
        ("take one family first", FAMILIES, CS, "(address.AddressFamily == family ? same : other)", "same"),
        ("try an address twice", FAMILIES, CS, "same.TryDequeue(out var a) && !result.Contains(a)", "same.TryDequeue(out var a)"),
        ("try every address", LONG, CS, "const int MaxAddresses = 16;", "const int MaxAddresses = 1000;"),
        ("check only the first address", INSIDE, CS, "options.Allow is { } allow && !allow(address)", "options.Allow is { } allow && !allow(address) && next == 1"),
        ("trust a literal", LITERAL, CS, "options.Allow is { } allow && !allow(address)", "!IPAddress.TryParse(host, out _) && options.Allow is { } allow && !allow(address)"),
        ("show the rule another form", INSIDE, CS, "raw.IsIPv4MappedToIPv6 ? raw.MapToIPv4() : raw;", "raw;"),
        ("ignore the caller's rule", OWN, CS, "!allow(address)) continue", "!allow(address) && next > 9) continue"),
        ("call shared addresses public", PUBLIC, CS, "                b[0] == 100 && (b[1] & 0xC0) == 64 ||\n", ""),
        ("call 6to4 public", PUBLIC, CS, "            !(b[0] == 0x20 && b[1] == 2) && ", "            "),
        ("call a mapped address public", PUBLIC, CS, "        if (address.IsIPv4MappedToIPv6) address = address.MapToIPv4();\n", "        if (address.IsIPv4MappedToIPv6) return true;\n"),
    ],
    "rust": [
        ("give no head start", SILENT, RS, "(self.running.is_empty() || now >= self.turn)", "true"),
        ("keep the delay after a refusal", HURRY, RS, "            // Do not let the next address wait for the delay.\n            self.turn = now;\n", ""),
        ("wait for a silent address", SILENT, RS, "(self.running.is_empty() || now >= self.turn)", "self.running.is_empty()"),
        ("forget the losers", SILENT, RS, "                Ok(None) => return Some(socket),", "                Ok(None) => { std::mem::forget(std::mem::take(&mut self.running)); return Some(socket); }"),
        ("give each address the whole limit", LIMIT, RS, "self.turn = now + target.attempt_delay; }", "self.turn = now + target.attempt_delay; self.deadline = now.checked_add(target.limit); }"),
        ("wait for the lookup for ever", HANG, RS, "if self.deadline.is_some_and(|it| now >= it)", "if self.lookup.is_none() && self.deadline.is_some_and(|it| now >= it)"),
        ("start a lookup for each connection", HANG, RS, "if !state.running {", "if true {"),
        ("take one family first", FAMILIES, RS, "[same.next(), other.next()]", "[same.next().or_else(|| other.next()), None]"),
        ("try an address twice", FAMILIES, RS, "if !result.contains(&address) { result.push(address); }", "result.push(address);"),
        ("try every address", LONG, RS, "const MAX_ADDRESSES: usize = 16;", "const MAX_ADDRESSES: usize = 1000;"),
        ("check only the first address", INSIDE, RS, "!allow(address.ip()))", "!allow(address.ip()) && self.next == 1)"),
        ("trust a literal", LITERAL, RS, "!allow(address.ip()))", "!allow(address.ip()) && target.names.host.parse::<IpAddr>().is_err())"),
        ("show the rule another form", INSIDE, RS, "found.iter().map(IpAddr::to_canonical)", "found.iter().copied()"),
        ("ignore the caller's rule", OWN, RS, "!allow(address.ip()))", "!allow(address.ip()) && self.next > 9)"),
        ("call shared addresses public", PUBLIC, RS, " | [100, 64..=127, ..]", ""),
        ("call 6to4 public", PUBLIC, RS, " | (0x2002, _)", ""),
        ("call a mapped address public", PUBLIC, RS, "match address.to_canonical() {", "match address {"),
    ],
    "rust-async": [
        ("miss the time of the next address", SILENT, RS, "if self.next == self.addresses.len() { return self.deadline; }", "return self.deadline;"),
        ("miss the end of a lookup", SPARE, RS, "            let _ = (&answer.bell).write(&1u64.to_le_bytes());\n", ""),
        ("keep sockets that lost", SILENT, RS, "                Ok(None) => return Some(socket),", "                Ok(None) => { std::mem::forget(std::mem::take(&mut self.running)); return Some(socket); }"),
        ("look up in the loop", BESIDE, RS, "        std::thread::Builder::new().spawn(move || {\n            let mut running = Running(names.clone(), Err(io::ErrorKind::Other), counted);\n            running.1 = names.resolve().map_err(|error| error.kind());\n        })?;",
         "        let _ = counted;\n        let found = names.resolve().map_err(|error| error.kind());\n        *answer.found.lock().unwrap() = Some(found);\n        let _ = (&answer.bell).write(&1u64.to_le_bytes());\n        return Ok(answer);"),
        ("give a failed opening's place away", PLACES, RA, "                drop(dial);\n                self.open -= 1;\n", "                drop(dial);\n"),
        ("lose the time of an opening", LIMIT, RA, "                self.soonest = earlier(self.soonest, earlier(dial.opening.wake(), job.until));\n", ""),
    ],
    "blood": [
        ("give no head start", SILENT, BL, "(opening.sockets.len_linear() == 0 || now >= opening.turn)", "true"),
        ("keep the delay after a refusal", HURRY, BL, "                    // Do not let the next address wait for the delay.\n                    opening.turn = now\n", ""),
        ("wait for a silent address", SILENT, BL, "(opening.sockets.len_linear() == 0 || now >= opening.turn)", "opening.sockets.len_linear() == 0"),
        ("forget the losers", SILENT, BL, "        std.sys.Poll.deregister_fd(mut poll, peer.borrow()) ?? ()\n        std.sys.Net.close(move peer) ?? ()\n    }\n}", "        std.sys.Poll.deregister_fd(mut poll, peer.borrow()) ?? ()\n        let _ = std.os.into_raw(move peer)\n    }\n}"),
        ("give each address the whole limit", LIMIT, BL, "                    opening.turn = now + options.attempt_delay_ms * 1000000\n", "                    opening.turn = now + options.attempt_delay_ms * 1000000\n                    opening.deadline = now + options.limit_ms * 1000000\n"),
        ("wait for the lookup for ever", HANG, BL, 'if now >= opening.deadline { return .Failed { error: std.sys.io_of(std.os.ETIMEDOUT, "") } }\n    if opening.round != NEVER {\n', "if opening.round != NEVER {\n"),
        ("keep the first answer", CHANGED, BL, "opening.round = target.names.with { mut s =>\n", "opening.round = target.names.with { mut s =>\n            if s.round != 0 { return 0 }\n"),
        ("take one family first", FAMILIES, BL, "if first == .Some(address.family()) { 0 } else { 1 }", "0"),
        ("try an address twice", FAMILIES, BL, "if !queues[queue].contains(address) { queues[queue].push(address) }", "queues[queue].push(address)"),
        ("try every address", LONG, BL, "priv const MAX_ADDRESSES: u64 = 16", "priv const MAX_ADDRESSES: u64 = 1000"),
        ("check only the first address", INSIDE, BL, "!address_allowed(options.allow, address)", "opening.next == 1 && !address_allowed(options.allow, address)"),
        ("trust a literal", LITERAL, BL, "step_attempts(target.options, target.fixed is .None,", "step_attempts(target.options, (try std.sys.IpAddr.parse(target.host)) is .Err(_),"),
        ("compare too few bits", OWN, BL, "(a_hi ^ b_hi) >> (64 - n) == 0", "(a_hi ^ b_hi) >> (72 - n) == 0"),
        ("call shared addresses public", PUBLIC, BL, " || (a == 100 && b & 0xc0 == 64)", ""),
        ("call 6to4 public", PUBLIC, BL, " && ip.hi >> 48 != 0x2002", ""),
        ("call a mapped address public", PUBLIC, BL, "match plain_address(address) {", "match address {"),
    ],
    "blood-async": [
        ("miss the end of a lookup", SPARE, BA, "serve_lookups(pool.core.target, || -> () { wake_loop(pool.core) })", "serve_lookups(pool.core.target, || -> () {})"),
        ("lose the time of an opening", LIMIT, BA, "            if until < engine.soonest { engine.soonest = until }\n            engine.openings", "            let _ = until\n            engine.openings"),
        ("give a failed opening's place away", PLACES, BA, "            engine.open -= 1\n            release_place(core, mut engine, origin)\n            done(tag, unopened(until, .Ended, .Some(error)))\n", "            done(tag, unopened(until, .Ended, .Some(error)))\n"),
    ],
}


def attempt(library, change=None):
    """The failing cases of one build."""
    builds, flag = library.removesuffix("-async"), ["--async"] if library.endswith("-async") else []
    with pools.altered(builds, [change[2:]] if change else []) as command:
        command = [*command, *flag]
        cases = client_connect.POOLED if flag else client_connect.CASES
        if change:
            cases = [case for case in cases if case[0] == change[1]]
            assert cases, f"no case {change[1]!r}"
        return client_connect.failures(command, cases)


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    with ThreadPoolExecutor(3) as pool:
        runs = [(library, change, pool.submit(attempt, library, change))
                for library in sys.argv[1:] or CHANGES for change in (None, *CHANGES[library])]
        missed = []
        for library, change, future in runs:
            found = future.result()
            if bool(found) != bool(change):
                missed.append(f"{library}: {found if change is None else f'{change[1]!r} accepts a client made to {change[0]}'}")
            elif change:
                print(f"{library} caught, {change[0]}: {found[0][:150]}", flush=True)
            else:
                print(library, "unaltered client passed", flush=True)
    assert not missed, "\n".join(missed)


if __name__ == "__main__":
    main()
