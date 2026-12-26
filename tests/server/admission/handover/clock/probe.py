"""Trace the two successful idle selections and bracket the final read in a disposable Blood example."""
from pathlib import Path
import shutil
import subprocess

from ...blood_timing.probe import HELLO, TRACE, change


def instrument_idle(source):
    source = change(source, "-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock }",
                    "-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock, std.sys.Stdio }", 2)
    source = change(source, "times[index].store(now, .SeqCst)", """times[index].store(now, .SeqCst)
    sample(now, index, "idle", now)""")

    # Capture the actual operands of patience(). A new load after the scan
    # could see a different worker's handover and give the wrong threshold.
    source = change(source, "should_give_up(listener: Acceptor, index: u64)",
                    "should_give_up(listener: Acceptor, index: u64, mut checked: u64, mut moved: u64)")
    source = change(source, "    if now - mine < patience(listener.moved.load(.SeqCst), now)",
                    """    checked = now
    moved = listener.moved.load(.SeqCst)
    if now - mine < patience(moved, now)""")
    source = change(source, "    let noticed = false", """    let noticed = false
    let first_at: u64 = 0
    let first_moved: u64 = 0""")
    source = change(source, """        let chosen = full && should_give_up(listener, index)
        if chosen && !noticed {""", """        let checked: u64 = 0
        let moved: u64 = 0
        let chosen = full && should_give_up(listener, index, mut checked, mut moved)
        if chosen && !noticed {
            first_at = checked
            first_moved = moved""")

    # Do no tracing I/O between the scans and the final recv. Report both
    # scans only when they led to that read. A zero-byte rescue denotes EOF.
    source = change(source, """            if arrived(peer, mut rx)? is .Some(next) { return next }
            return .Expired""", """            let times = listener.since.view_of()
            let since = times[index].load(.SeqCst)
            let before = std.sys.Clock.now()
            let observed = arrived(peer, mut rx)?
            let after = std.sys.Clock.now()
            sample(first_at, index, "notice", first_moved)
            sample(checked, index, "select", moved)
            sample(before, index, "probe", since)
            if observed is .Some(next) {
                sample(after, index, "rescued", rx.len())
                return next
            }
            sample(after, index, "retire", since)
            return .Expired""")
    return source + TRACE


def prepare(work: Path, root: Path):
    app = work / HELLO
    lib = work / "src/blood"
    for dest in (app, lib):
        dest.mkdir(parents=True)
        for file in (root / dest.relative_to(work)).glob("[!.]*.blood"):
            shutil.copy(file, dest)
    (work / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{HELLO}"] }}\n')


def instrument(work: Path, *, trial=False):
    app = work / HELLO
    lib = work / "src/blood"
    # Use the example's existing getpeername provider, still with no
    # per-address cap. The remote port identifies a single loopback client.
    path = app / "main.blood"
    source = change(path.read_text(), """        if options.max_connections_per_address == 0 {
            wire.listen(options, app)?
        } else {
            provide { Posix, HostAddress } {""", """        provide { Posix, HostAddress } {""")
    path.write_text(change(source, """                budget.listen_with_addresses(.None, options, app)?
            }
        }""", """                budget.listen_with_addresses(.None, options, app)?
        }"""))

    path = lib / "shutdown.blood"
    source = change(path.read_text(), "        take_slot(listener)", """        let remote = match PeerAddress.lookup(peer) {
            .Some(.V4 { port, .. }) => port.to_u64(),
            .Some(.V6 { port, .. }) => port.to_u64(),
            .None => 0,
        }
        sample(std.sys.Clock.now(), index, "accept", remote)
        take_slot(listener)""")
    path.write_text(change(source, "defer { leave_slot(listener, index) }", """defer {
            leave_slot(listener, index)
            sample(std.sys.Clock.now(), index, "leave", 0)
        }"""))

    path = lib / "idle.blood"
    source = instrument_idle(path.read_text())
    if trial:
        source = change(source, "if now - mine < patience(moved, now) || !is_full(listener)",
                        """let threshold = if moved >= mine { QUIET_NS } else { patience(moved, now) }
    if now - mine < threshold || !is_full(listener)""")
    path.write_text(source)
    path = lib / "application.blood"
    source = change(path.read_text(), "else if prepared is .None { Handler.handle_selected(app, req.request, chosen, mut res) }",
                    """else if prepared is .None {
                sample(std.sys.Clock.now(), index, "admit", i + 1)
                Handler.handle_selected(app, req.request, chosen, mut res)
            }""")
    path.write_text(change(source, "                    finish_write(until, flush)?",
                           """                    finish_write(until, flush)?
                    sample(std.sys.Clock.now(), index, "reply", if req.close { 1 } else { 0 })"""))


def compile_example(work: Path) -> Path:
    app = work / HELLO
    subprocess.run(["blood", "build", "-o", "probe"], cwd=app, check=True, timeout=300)
    return app / "probe"


def build(work: Path, root: Path, *, trial=False) -> Path:
    prepare(work, root)
    instrument(work, trial=trial)
    return compile_example(work)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new directory for the disposable build")
    parser.add_argument("root", type=Path, help="checkout or archive with src/blood and examples/blood")
    parser.add_argument("--trial", action="store_true", help="keep the longer wait after a move during idle")
    args = parser.parse_args()
    print(build(args.work, args.root, trial=args.trial))
