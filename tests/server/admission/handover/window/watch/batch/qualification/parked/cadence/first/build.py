"""Build one disposable Blood server with a switchable delay around the first refill."""
from hashlib import sha256
from pathlib import Path
import sys
from unittest.mock import patch

from ...trace import build as trace
from ..build import candidate, probe

change = probe.change


def watcher(source):
    source = change(source, "priv linear struct Watch {", """priv linear struct Watch {
    paused: bool = false,""")
    source = change(source, "        accept_some(listener, options, mut state, 1)", """        let mode = options.schedule
        let pause = !state.paused && mode != 0 && mode != 5
        if pause && mode == 1 { hold(mode) ?? () }
        accept_some(listener, options, mut state, 1)
        if pause && mode != 1 { hold(mode) ?? () }
        state.paused = true""")
    source = change(source, r'''                std.sys.Stdio.write_out("A $place $now $remote $stamp\n") ?? ()
            }
        }''', r'''                std.sys.Stdio.write_out("A $place $now $remote $stamp\n") ?? ()
            }
        }
        // For an inline replacement with input, offer work immediately
        // instead of requiring the next poll loop to deliver the event.
        if count == 1 && (options.schedule == 3 || options.schedule == 5) {
            let job = listener.room.table.with { table =>
                if table.seats[place] is .Some(g) && ready_now(g.peer) {
                    return call(listener, mut table, place, true, false)
                }
                Option<Guest>.None
            }
            if move job is .Some(next) {
                let stamp = std.sys.Clock.now()
                std.sys.Stdio.write_out("D $place $now $stamp\n") ?? ()
                send_job(listener, .Serve(move next))
            }
        }''')
    return source + r'''
priv fn hold(mode: u16) needs { std.sys.Clock, std.sys.Poll, std.sys.Stdio } fails { std.sys.IoError } {
    let poll = std.sys.Poll.open()?
    defer { let _ = try std.sys.Poll.close(mut poll) }
    let events: Vec<std.sys.PollEvent> = []
    let start = std.sys.Clock.now()
    let duration: u64 = if mode == 4 { 30000000 } else { 130000000 }
    let _ = std.sys.Poll.wait(mut poll, mut events, .Some(duration))?
    let end = std.sys.Clock.now()
    std.sys.Stdio.write_out("P $mode $start $end\n") ?? ()
}
'''


def decision(source):
    # Use distinct return codes for each branch. Leave all tests in order.
    head, rest = source.split("priv fn hand_over(")
    body, tail = rest.split("\n}", 1)
    body = change(body, ") -> bool needs", ") -> (u64, u64, u64) needs")
    body = change(body, "if claim_live(held, now) || !has_queued_peer(listener) { return false }",
                  """if claim_live(held, now) { return false }
    let queued = has_queued_peer(listener)
    let checked = std.sys.Clock.now()
    if !queued { return false }""")
    returns = body.split("return false")
    if len(returns) != 8:
        raise ValueError("unexpected handover branches")
    body = returns[0]
    for code, part in enumerate(returns[1:], 1):
        clock = "0" if code == 1 else "now"
        poll = "0" if code <= 4 else "checked"
        body += f"return ({code}, {clock}, {poll})" + part
    return head + "priv fn hand_over(" + change(body, "\n    true", "\n    (8, now, checked)") + "\n}" + tail


def instrument(dest):
    lib = dest / "src/blood"
    path = lib / "room.blood"
    path.write_text(watcher(path.read_text()))
    path = lib / "idle.blood"
    path.write_text(decision(path.read_text()))
    path = lib / "listener.blood"
    source = change(path.read_text(), "pub struct ServerOptions {", "pub struct ServerOptions {\n    pub schedule: u16 = 0,")
    path.write_text(add_output(source, ("pub fn ServerProtocol.serve_connection",)))
    path = lib / "shutdown.blood"
    path.write_text(add_output(path.read_text(), ("priv fn abandon<", "priv fn end_upload<", "priv fn visit_guest<")))
    path = lib / "application.blood"
    source = add_output(path.read_text(), ("    flush: () -> bool)", "    flush: () -> bool, mut exchange:"))
    path.write_text(change(source, "                    req.close = hand_over(full, index, began, peer, mut rx)", r'''
                    let entered = std.sys.Clock.now()
                    let (code, age, checked) = hand_over(full, index, began, peer, mut rx)
                    req.close = code == 8
                    let decided = std.sys.Clock.now()
                    std.sys.Stdio.write_out("H $index $began $i $entered $code $age $checked $decided\n") ?? ()'''))
    path = dest / probe.HELLO / "main.blood"
    path.write_text(change(path.read_text(), "        let .Some(app) = wire.project", r'''        if args.len() != 4 { return 2 }
        options.schedule = std.num.parse_u16(args[3]) catch {
            std.Malformed { .. } => return 2,
            std.Overflow {} => return 2,
        }
        let mode = options.schedule
        std.sys.Stdio.write_out("M $mode\n")?
        let .Some(app) = wire.project'''))


def add_output(source, starts):
    for prefix in starts:
        [line] = [s for s in source.splitlines() if s.startswith(prefix)]
        source = change(source, line, change(line, "needs { ", "needs { std.sys.Stdio, "))
    return source


def build(dest):
    # Reuse the port and retirement trace, adding our changes to the
    # temporary sources before the sole compiler invocation.
    compile_example = probe.compile_example
    base = trace.patch

    def compile_trace(path):
        instrument(path)
        return compile_example(path)

    with patch.object(trace, "patch", lambda *a, **k: candidate(base(*a, **k))), \
            patch.object(trace.probe, "compile_example", compile_trace):
        trace.build(dest)
    print("handover source", sha256((dest / "src/blood/idle.blood").read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
