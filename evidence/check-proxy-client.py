"""Check that tests/library/proxy.py rejects a proxy that breaks a rule of spec/PROXY.md.

Each change is made in a copy of one library and must fail the named case."""
from pathlib import Path
import importlib
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import proxy

BUILDS = importlib.import_module("evidence.check-client-pool").BUILDS
PROXY, REPLY = "src/csharp/Proxy.cs", "src/csharp/ClientReply.cs"
RATTLE, BLOOD = "src/rattle/src/proxy.rs", "src/blood/proxy.blood"
# What is broken, the case that must fail, the file, its text and the altered text.
CHANGES = {
    "csharp": [
        ("close in the ordinary way on a client that stopped", "a client that stops reading leaves nothing in the kernel", "src/csharp/Application.cs", "if (connection.CutReply || ", "if ("),
        ("keep what Connection names", "fields that Connection names go", PROXY, " || named.Contains(name)) continue;\n            if (name == \"max", ") continue;\n            if (name == \"max"),
        ("keep a known field for one connection", "fields for one connection go", PROXY, '"keep-alive", "te", "trailer"', '"te", "trailer"'),
        ("pass our login on", "fields for one connection go", PROXY, ', "proxy-authorization"\n', "\n"),
        ("believe a client's address", "a client cannot fake our fields", PROXY, 'name.StartsWith("x-forwarded-", StringComparison.Ordinal) || named', "named"),
        ("believe a field of our own", "a client cannot fake our fields", PROXY, "removed = [.. Hop, .. Written, .. own];", "removed = [.. Hop, .. Written];"),
        ("overlook an underscore", "a client cannot fake our fields with an underscore", PROXY, "name.Replace('_', '-').ToLowerInvariant()", "name.ToLowerInvariant()"),
        ("remove what the client named at the end", "a client cannot name our fields away", PROXY, "        outgoing.Headers.AddRange(kept);", "        outgoing.Headers.AddRange(kept.Where(field => !named.Contains(Fold(field.Name))));"),
        ("replace Via", "Via grows", PROXY, "via == null ? $\"1.1 {options.Name}\" : $\"{via}, 1.1 {options.Name}\"", "$\"1.1 {options.Name}\""),
        ("do not notice a loop", "a loop is refused", PROXY, "if (Mentions(field.Value, options.Name)) return new(508);", ""),
        ("let Connection hide a loop", "a loop that Connection hides is refused", PROXY, "if (Mentions(field.Value, options.Name))", "if (!named.Contains(name) && Mentions(field.Value, options.Name))"),
        ("leave Max-Forwards alone", "Max-Forwards of OPTIONS goes down by one", PROXY, "Math.Min(more - 1, options.MaxForwards)", "Math.Min(more, options.MaxForwards)"),
        ("forward at zero", "Max-Forwards of OPTIONS ends here", PROXY, "if (hops == 0)", "if (hops < 0)"),
        ("forward TRACE", "TRACE is refused", PROXY, 'request.Method is "CONNECT" or "TRACE"', 'request.Method is "CONNECT"'),
        ("allow a parent segment", "an encoded parent segment", PROXY, 'segment.Replace("%2e", ".", StringComparison.OrdinalIgnoreCase)', "segment"),
        ("decode the target", "bytes of a target stay as they are", PROXY, "if (target[0] is '/' or '*') return target;", "if (target[0] is '/' or '*') return Uri.UnescapeDataString(target);"),
        ("send an absolute target on", "an absolute target", PROXY, "if (target[0] is '/' or '*') return target;", "if (target.Length > 0) return target;"),
        ("ask for / instead of *", "OPTIONS for the whole server", PROXY, 'request.Method == "OPTIONS" ? "*" : "/"', '"/"'),
        ("keep hop fields of a reply", "fields of a reply", PROXY, 'if (Hop.Contains(name) || name is "content-length"', 'if (name is "content-length"'),
        ("keep what a reply's Connection names", "fields of a reply", PROXY, 'or "date" || named.Contains(name)) continue;', 'or "date") continue;'),
        ("call a value we cannot write a success", "a value that we cannot write", PROXY, "|| field.Value.Any(static c => c is not ('\\t' or (>= ' ' and <= '~')))) return null;", ") return null;"),
        ("forget the length of a reply to HEAD", "a reply to HEAD", PROXY, "head ? Stated(reply.Headers) : reply.ContentLength;", "reply.ContentLength;"),
        ("keep 32 bits of a length", "a reply of more than 4 GiB", PROXY, "Stated(reply.Headers) : reply.ContentLength;", "Stated(reply.Headers) : (int?)reply.ContentLength;"),
        ("do not say that content is expected", "the origin allows the content", PROXY, "ExpectContinue = asked,", "ExpectContinue = asked && source == null,"),
        ("read a request after content that never came", "the same client's next request after an early 417 and no 100", "src/csharp/Application.cs", "CloseAfterRequest(close, body.IsComplete)", "CloseAfterRequest(close, true)"),
        ("reuse a connection after an early final reply", "another request after an early 417 and no 100", "src/csharp/ClientWire.cs",
         "                    ShutdownSend();\n                    return (await CompleteClientReplyAsync(status, mode, size), false);",
         "                    return (await CompleteClientReplyAsync(status, mode, size), true);"),
        ("grant the content at once", "the origin allows the content", "src/csharp/ServerApplication.cs", "head.Continue && !late", "head.Continue && (late || !late)"),
        ("never grant the content", "the origin allows the content", "src/csharp/HttpRequestBody.cs", "if (!Grant) return default;", "if (Grant || !Grant) return default;"),
        ("drop interim replies", "an interim reply passes before the final one", PROXY, "try { await body.InterimAsync(bytes, cancellation); }", "try { await Task.Yield(); }"),
        ("pass a 100 on twice", "an interim reply passes before and after the origin allows the content", PROXY, "asked && interim.StatusCode == 100 ? default : ", ""),
        ("send an interim reply to HTTP/1.0", "an HTTP/1.0 client gets no interim reply", "src/csharp/ServerApplication.cs", "        if (legacyPeer) return;\n        await transport.WriteAsync(head", "        await transport.WriteAsync(head"),
        ("answer after half an interim reply", "nothing follows half an interim reply", "src/csharp/HttpRequestBody.cs", "        cut = true;\n", ""),
        ("wait for content that nobody wants", "a refusal does not wait for the content", PROXY, "try { await body.WaitAsync(either.Token); }", "try { await Task.Yield(); }"),
        ("wait for the size of the next chunk", "a refusal after a whole chunk", "src/csharp/ServerApplication.cs", "if (afterChunk && payloadLeft == 0 &&", "if (false &&"),
        ("hold a success until the request ends", "a success passes while the request goes on", PROXY, "else if (reply.HasContent) both = await source.PauseAsync();", "else if (reply.HasContent) await source.EndedAsync(reply);"),
        ("end an early reply well when one side fails", "the origin stops in the middle of both", PROXY, "// This ends when both directions have.\n                await using (reply) await reply.CopyToAsync(new Sink(body));", "// This ends when both directions have.\n                await using (reply) try { await reply.CopyToAsync(new Sink(body)); } catch (Exception) { }"),
        ("refuse empty content", "100 Continue for content that is empty", PROXY, "            Forwarded = true,\n", ""),
        ("take a timeout for a bad reply", "an origin that never answers", PROXY, "ClientFailureReason.TimedOut => 504,\n", ""),
        ("take a full pool for a bad reply", "no place in the pool", PROXY, "ClientFailureReason.PoolFull or ClientFailureReason.PoolClosed => 503,\n", ""),
        ("close after a reply without content", "a reply to HEAD", REPLY, "&& content) stop.Cancel();", ") stop.Cancel();",
         # Such an exchange ends by itself, often before the mistake can stop it. Leave it time.
         REPLY, "head.TrySetResult(value);", "head.TrySetResult(value);\n            Thread.Sleep(20);"),
        ("end a short reply well", "a reply cut short never looks whole", PROXY, "async (body, _) =>\n            {\n                await using (reply) await reply.CopyToAsync(new Sink(body));", "async (body, _) =>\n            {\n                await using (reply) try { await reply.CopyToAsync(new Sink(body)); } catch (Exception) { }"),
        ("keep a reply that nobody reads", "a client that leaves gives its connection up", REPLY, "await destination.WriteAsync(bytes, cancellation);", "try { await destination.WriteAsync(bytes, cancellation); } catch (Exception) { }",
         # The proxy also looks for the client every second. Either finds that it left.
         PROXY, "if (!gone) return;", "if (!gone || Look > TimeSpan.Zero) return;"),
        ("use a connection with bytes left over", "another reply right after a reply 304", "src/csharp/ClientWire.cs", "ClientReuse(close, end - pos)", "ClientReuse(close, 0)"),
        ("never look for the client", "a client that closes while the origin is silent", "src/csharp/Proxy.cs", "if (!gone) return;", "if (!gone || Look > TimeSpan.Zero) return;"),
        ("keep the exchange of a reply that is dropped", "a client that aborts its upload as the reply begins", "src/csharp/Application.cs", "try { lifetime.Cancel(); }", "try { }"),
        ("collect a reply before sending any of it", "a slow client holds back the other side", "src/csharp/Proxy.cs",
         "async (body, _) =>\n            {\n                await using (reply) await reply.CopyToAsync(new Sink(body));",
         "async (body, _) =>\n            {\n                await using (reply) { var all = new MemoryStream(); await reply.CopyToAsync(all); await body.WriteAsync(all.ToArray(), default); }"),
    ],
    "blood": [
        ("read a request after content that never came", "the same client's next request after an early 417 and no 100", BLOOD, "req.close || (!whole && status >= 400) ||", "req.close ||",
         BLOOD, "went.closing || !cursor.complete", "went.closing"),
        ("reuse a connection after an early final reply", "another request after an early 417 and no 100", "src/blood/connection.blood",
         "if waiting || refused { std.sys.Net.shutdown_write", "if refused { std.sys.Net.shutdown_write", "src/blood/connection.blood",
         "client_reuse(waiting || refused || msg.close", "client_reuse(refused || msg.close", "src/blood/connection.blood",
         "if !state.release { return move reply }", "if !state.release { client.ready = state.ready; return move reply }"),
        ("forget that a reply had begun", "a client that stops reading leaves nothing in the kernel", BLOOD, "exchange.partial = went.partial && !went.output.handed_over", "exchange.partial = false"),
        ("keep what Connection names", "fields that Connection names go", BLOOD, 'proxy_field(proxy, key) || listed(named, key) { continue }\n        if options', 'proxy_field(proxy, key) { continue }\n        if options'),
        ("keep a known field for one connection", "fields for one connection go", BLOOD, ' || same(key, "keep-alive")', ''),
        ("pass our login on", "fields for one connection go", BLOOD, ' || same(key, "proxy-authorization")', ''),
        ("believe a client's address", "a client cannot fake our fields", BLOOD, 'if key.len >= 12 && same(key[0..12], "x-forwarded-") { return true }', 'if same(key, "x-forwarded-for") { return true }'),
        ("believe a field of our own", "a client cannot fake our fields", BLOOD, 'written_field(key) || proxy_field(proxy, key) || listed', 'written_field(key) || proxy_field(ProxyOptions { name: \"\" }, key) || listed'),
        ("overlook an underscore", "a client cannot fake our fields with an underscore", BLOOD, 'if c == 95 { 45 } else if', 'if'),
        ("remove what the client named at the end", "a client cannot name our fields away", BLOOD, '    for i in 0..added.len() {\n        let name = added[i].name.view_of()\n        let known = folded(name)\n        let key = known.view_of()\n', '    for i in 0..added.len() {\n        let name = added[i].name.view_of()\n        let known = folded(name)\n        let key = known.view_of()\n        if listed(named, key) { continue }\n'),
        ("replace Via", "Via grows", BLOOD, '    if via.len() != 0 { via.push_str(", ") }\n    via.push_str("1.1 ")', '    via.clear()\n    via.push_str("1.1 ")'),
        ("do not notice a loop", "a loop is refused", BLOOD, '            if mentions(value, proxy.name) { return plain_reply(508) }\n', ''),
        ("let Connection hide a loop", "a loop that Connection hides is refused", BLOOD, 'if mentions(value, proxy.name)', 'if !listed(named, key) && mentions(value, proxy.name)'),
        ("leave Max-Forwards alone", "Max-Forwards of OPTIONS goes down by one", BLOOD, 'if more - 1 < proxy.max_forwards { more - 1 }', 'if more - 1 < proxy.max_forwards { more }'),
        ("forward at zero", "Max-Forwards of OPTIONS ends here", BLOOD, '        if more == 0 { return allow_reply(200) }\n        let left = if more - 1 <', '        let left = if more == 0 { more } else if more - 1 <'),
        ("forward TRACE", "TRACE is refused", BLOOD, ' || std.bytes.eq(method, b"TRACE")', ''),
        ("keep hop fields of a reply", "fields of a reply", BLOOD, 'if hop_field(key) || same(key, "content-length") || same(key, "date")', 'if same(key, "content-length") || same(key, "date")'),
        ("keep what a reply's Connection names", "fields of a reply", BLOOD, 'same(key, "date") || listed(named, key) { continue }', 'same(key, "date") { continue }'),
        ("forget the length of a reply to HEAD", "a reply to HEAD", BLOOD, 'res.stream = .Some(Stream { length })', 'res.stream = .Some(Stream { length: if head { .None } else { length } })'),
        ("do not say that content is expected", "the origin allows the content", BLOOD, '    sent.expect_continue = turn.waits && source is .Some(_)\n', ''),
        ("grant the content at once", "the origin allows the content", "src/blood/application.blood", "if continued && !again && !forwarding {", "if !again && continued {"),
        ("never grant the content", "the origin allows the content", BLOOD, '    !out.begun && (try send_continue(peer, mut out.tx, until)) is .Ok(_)', '    !out.begun && until > 0'),
        ("drop interim replies", "an interim reply passes before the final one", BLOOD, "return (asked && status == 100) || relay_interim(", "return status != 0 || relay_interim("),
        ("pass a 100 on twice", "an interim reply passes before and after the origin allows the content", BLOOD, "return (asked && status == 100) || relay_interim(", "return relay_interim("),
        ("send an interim reply to HTTP/1.0", "an HTTP/1.0 client gets no interim reply", BLOOD, "    if req.invitation == LEGACY_PEER { return true }\n", ""),
        ("answer after half an interim reply", "nothing follows half an interim reply", BLOOD, "            out.begun = true\n            out.output = Output { remaining: .None, chunked: false, until, failed: true }\n            out.broken = transport_error(error, until)\n", ""),
        ("wait for content that nobody wants", "a refusal does not wait for the content", "src/blood/client_upload.blood", '            if stop.is_set() {\n                std.tasks.Task.cancel(move writer)\n                return move reply\n            }\n', ''),
        ("refuse empty content", "100 Continue for content that is empty", "src/blood/connection.blood", " && !client.heads, body", ", body"),
        ("take a timeout for a bad reply", "an origin that never answers", BLOOD, 'if fault is .TimedOut { 504 } else { 502 }', '502'),
        ("take a full pool for a bad reply", "no place in the pool", BLOOD, '        .Full => 503,\n', ''),
        ("end a short reply well", "a reply cut short never looks whole", BLOOD, 'if !(result is .Reply { .. }) || went.output.failed { return .Broken }', 'if went.output.failed { return .Broken }'),
        ("keep a reply that nobody reads", "a client that leaves gives its connection up", BLOOD, "    outflow.with { mut out => write_out(peer, mut out, data) }", "    let _ = outflow.with { mut out => write_out(peer, mut out, data) }\n    true"),
        ("use a connection with bytes left over", "another reply right after a reply 304", "src/blood/connection.blood", "msg.close, state.rx.len())", "msg.close, 0)"),
        ("never look for the client", "a client that closes while the origin is silent", "src/blood/proxy.blood", "if hung_up(asker)? { fail", "if false { fail"),
        ("send a request for a client that left", "a client that leaves while it waits for a place", "src/blood/client_pool.blood", "std.sys.Clock.now() - start >= LOOK_NS &&", "false &&"),
        ("allow a parent segment", "an encoded parent segment", BLOOD, "if target[i] == 46 || coded {", "if target[i] == 46 {"),
        ("send an absolute target on", "an absolute target", BLOOD, "if target.len == 0 || target[0] == 47 || target[0] == 42 {", "if target.len != 0 {"),
        ("ask for / instead of *", "OPTIONS for the whole server", BLOOD, 'if std.bytes.eq(method, b"OPTIONS") { "*" } else { "/" }', 'if method.len == 0 { "*" } else { "/" }'),
        ("call a value we cannot write a success", "a value that we cannot write", BLOOD, "    if encoded is .Invalid { return false }\n", "    out.begun = true\n    if encoded is .Invalid { return false }\n"),
        ("free the place before the content", "a client that leaves gives its connection up", "src/blood/client_pool.blood", "    client.used = false\n", "    client.used = false\n    if streaming { give(.Empty) }\n"),
    ],
    # A rustc build of the Rattle source. It carries no native verdict.
    "rust": [
        ("keep what Connection names", "fields that Connection names go", RATTLE, 'known.starts_with("x-forwarded-") || named.contains(&known) { continue; }', 'known.starts_with("x-forwarded-") { continue; }'),
        ("keep a known field for one connection", "fields for one connection go", RATTLE, '"keep-alive", "te", "trailer"', '"te", "trailer"'),
        ("pass our login on", "fields for one connection go", RATTLE, ', "proxy-authorization",\n', ",\n"),
        ("believe a client's address", "a client cannot fake our fields", RATTLE, 'known.starts_with("x-forwarded-") || named', "named"),
        ("believe a field of our own", "a client cannot fake our fields", RATTLE, "WRITTEN.contains(&known.as_str()) || self.own.contains(&known)", "WRITTEN.contains(&known.as_str())"),
        ("overlook an underscore", "a client cannot fake our fields with an underscore", RATTLE, "name.replace('_', \"-\").to_ascii_lowercase()", "name.to_ascii_lowercase()"),
        ("remove what the client named at the end", "a client cannot name our fields away", RATTLE, "        Ok(Outgoing { headers,", "        headers.retain(|(name, _)| !named.contains(&fold(name)));\n        Ok(Outgoing { headers,"),
        ("replace Via", "Via grows", RATTLE, "match via { None => ours, Some(before) => [&before[..], b\", \", &ours].concat() }", "ours"),
        ("do not notice a loop", "a loop is refused", RATTLE, "if mentions(value, &self.options.name) { return refuse(508); }", ""),
        ("let Connection hide a loop", "a loop that Connection hides is refused", RATTLE, "if mentions(value, &self.options.name)", "if !named.contains(&known) && mentions(value, &self.options.name)"),
        ("leave Max-Forwards alone", "Max-Forwards of OPTIONS goes down by one", RATTLE, "(more - 1).min(", "more.min("),
        ("forward at zero", "Max-Forwards of OPTIONS ends here", RATTLE, "if hops == Some(0) { return Err(allow(200)); }\n        if let Some(more) = hops {", "if let Some(more) = hops.map(|left| left.max(1)) {"),
        ("forward TRACE", "TRACE is refused", RATTLE, '"CONNECT" | "TRACE")', '"CONNECT")'),
        ("allow a parent segment", "an encoded parent segment", RATTLE, '.replace("%2e", ".")', ""),
        ("ask for / instead of *", "OPTIONS for the whole server", "src/rattle/src/target.rs", 'path.is_empty() && method == "OPTIONS"', 'path == "*" && method == "OPTIONS"'),
        ("keep hop fields of a reply", "fields of a reply", RATTLE, 'if HOP.contains(&known.as_str()) || matches!(known.as_str(), "content-length"', 'if matches!(known.as_str(), "content-length"'),
        ("keep what a reply's Connection names", "fields of a reply", RATTLE, '"content-length" | "date") || named.contains(&known)', '"content-length" | "date")'),
        ("call a value we cannot write a success", "a value that we cannot write", RATTLE, "\n            || !value.iter().all(|&c| c == 9 || (32..=126).contains(&c)) { return None; }", " { return None; }"),
        ("forget the length of a reply to HEAD", "a reply to HEAD", RATTLE, "if head { stated(&headers) } else { reply.content_length() }", "reply.content_length()"),
        ("do not say that content is expected", "the origin allows the content", RATTLE, "sent.expect_continue = outgoing.expect;", ""),
        ("grant the content at once", "the origin allows the content", "src/rattle/src/lib.rs", "let later = expects && !buffer && self.options.continue_on_read;", "let later = false;"),
        ("never grant the content", "the origin allows the content", "src/rattle/src/request_body.rs", "let Some((write, body)) = self.grant.take()", "let Some((write, body)) = self.grant.take().filter(|_| false)"),
        ("drop interim replies", "an interim reply passes before the final one", RATTLE, "sent.interim = Some(&pass);", "let _ = &pass;"),
        ("pass a 100 on twice", "an interim reply passes before and after the origin allows the content", RATTLE, "            if asked && status == 100 { return Ok(()); }\n", ""),
        ("send an interim reply to HTTP/1.0", "an HTTP/1.0 client gets no interim reply", "src/rattle/src/lib.rs", "if !buffer && !h.legacy { input", "if !buffer { input"),
        ("answer after half an interim reply", "nothing follows half an interim reply", RATTLE, "        if cut.load(Ordering::Acquire) { body.cut(); }\n", ""),
        ("wait for content that nobody wants", "a refusal does not wait for the content", RATTLE, "&|| { let _ = (&bell).write(&1u64.to_le_bytes()); }, asker, true)", "&|| {}, asker, true)"),
        ("wait for the size of the next chunk", "a refusal after a whole chunk", "src/rattle/src/request_body.rs", "let owed = self.left == 0 &&", "let owed = false &&"),
        ("hold a success until the request ends", "a success passes while the request goes on", RATTLE, "asker, true)", "asker, false)"),
        ("reuse a connection in the middle of a request", "a whole success comes before the request ends, and another request", "src/rattle/src/connection.rs", "if rest.owed { self.parked = Some(rest.reader); }", "if rest.owed { self.reader = Some(rest.reader); }"),
        ("read a request after content that never came", "the same client's next request after an early 417 and no 100", "src/rattle/src/lib.rs", "outbound::request_close(close, input.is_complete()) != 0", "outbound::request_close(close, true) != 0"),
        ("reuse a connection after an early final reply", "another request after an early 417 and no 100", "src/rattle/src/connection.rs",
         "(Some(response), _) => (response, true),", "(Some(response), _) => (response, false),", "src/rattle/src/connection.rs",
         "                let _ = reader.get_ref().shutdown_write();\n                let mut content", "                let mut content"),
        ("forget the connection of an early reply", "a whole success comes before the request ends", RATTLE, "            reply.sent();\n", ""),
        ("start the count again after the pause", "a whole success comes before the request ends", "src/rattle/src/source.rs", "            self.left -= n;", "            self.left -= n.min(5);"),
        ("say that an early reply is whole when one side fails", "the origin stops in the middle of both", RATTLE, ".map(|_| ()).map_err(|_| io::ErrorKind::BrokenPipe.into()))?;", ".map(|_| ()).or(Ok(())))?;"),
        ("refuse empty content", "100 Continue for content that is empty", "src/rattle/src/connection.rs", "request.expect_continue && out.paused.is_none()", "request.expect_continue"),
        ("take a timeout for a bad reply", "an origin that never answers", RATTLE, "ClientPoolError::Failed { fault: ClientFault::TimedOut, .. } => 504,\n", ""),
        ("take a full pool for a bad reply", "no place in the pool", RATTLE, "ClientPoolError::Full | ClientPoolError::Closed => 503,\n", ""),
        ("give a reply up although it has no content", "a reply to HEAD", "src/rattle/src/connection.rs", "h.mode == Mode::Empty || h.mode == Mode::Fixed && (h.size == 0 ||", "h.mode == Mode::Fixed && (h.size == 0 ||"),
        ("end a short reply well", "a reply cut short never looks whole", RATTLE, "Err(_) => Err(io::ErrorKind::BrokenPipe.into()) }", "Err(_) => Ok(()) }"),
        ("keep a reply that nobody reads", "a client that leaves gives its connection up", RATTLE, "        self.0.write(bytes)?;\n", "        let _ = self.0.write(bytes);\n"),
        ("use a connection with bytes left over", "another reply right after a reply 304", "src/rattle/src/lib.rs", "(!closing && buffered == 0) as u8", "(!closing) as u8"),
        ("never look for the client", "a client that closes while the origin is silent", "src/rattle/src/client_pool.rs", "if shutdown::left(asker) { return", "if false { return"),
        ("send a request for a client that left", "a client that leaves while it waits for a place", "src/rattle/src/client_pool.rs", "asker != NOBODY && start", "false && start"),
        ("free the place before the content", "a client that leaves gives its connection up", "src/rattle/src/client_pool.rs", "lease: left.map(|_| lease) })", "lease: None })"),
    ],
}


def main():
    missed = 0
    for name in sys.argv[1:] or CHANGES:
        folders, steps, command = BUILDS[name]
        cases = {case: (case, *rest) for case, *rest in proxy.CASES}
        with tempfile.TemporaryDirectory(prefix="proxy.") as folder:
            copy = Path(folder)
            for part in folders:
                shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns(".blood"))
            shutil.copy(ROOT / "global.json", copy)
            (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
            run = [part if part in ("dotnet", "--async") else str(copy / part) for part in command]

            def build():
                for where, step in steps:
                    result = subprocess.run(step, cwd=copy / where, capture_output=True, text=True)
                    if result.returncode:
                        raise SystemExit(result.stdout[-3000:] + result.stderr[-3000:])

            build()
            if found := proxy.failures(run):
                raise SystemExit(f"{name} fails unaltered: {found}")
            print(name, "unaltered proxy passed", flush=True)
            for label, case, *edits in CHANGES[name]:
                originals = {}
                for path, old, new in zip(*[iter(edits)] * 3, strict=True):
                    file = copy / path
                    text = file.read_text()
                    originals.setdefault(file, text)
                    if text.count(old) != 1:
                        raise SystemExit(f"The code moved: {label}, {text.count(old)} times")
                    file.write_text(text.replace(old, new))
                build()
                found = proxy.failures(run, [cases[case]])
                for file, text in originals.items():
                    file.write_text(text)
                missed += not found
                print(f"{name} caught, {label}: {found[0][:150]}" if found else f"{name}: NOBODY NOTICED: {label}", flush=True)

    raise SystemExit(missed != 0)


if __name__ == "__main__":
    main()
