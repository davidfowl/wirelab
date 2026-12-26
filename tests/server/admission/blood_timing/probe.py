"""Instrument only disposable Blood copies. Use the example's peer lookup."""
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[4]
HELLO = "examples/blood"
STORE = "comparison/boundary/blood"

TRACE = r'''
priv fn sample(ns: u64, index: u64, event: str, value: u64) needs { std.sys.Stdio } {
    std.sys.Stdio.write_out("$ns $index $event $value\n") ?? ()
}
'''


def change(source, old, new, count=1):
    if source.count(old) != count:
        raise ValueError(f"Expected {count} copies of {old!r}")
    return source.replace(old, new)


def instrument(lib, control):
    path = lib / "shutdown.blood"
    source = change(path.read_text(), "        take_slot(listener)", """        let remote = match PeerAddress.lookup(peer) {
            .Some(.V4 { port, .. }) => port.to_u64(),
            .Some(.V6 { port, .. }) => port.to_u64(),
            .None => 0,
        }
        sample(std.sys.Clock.now(), index, "accept", remote)
        take_slot(listener)
        sample(std.sys.Clock.now(), index, "enter", 0)""")
    source = change(source, "defer { leave_slot(listener, index) }", """defer {
            sample(std.sys.Clock.now(), index, "leave", 0)
            leave_slot(listener, index)
        }""")
    path.write_text(source)
    path = lib / "idle.blood"
    source = change(path.read_text(), "-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock }",
                    "-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock, std.sys.Stdio }", 2)
    source = change(source, "if rx.len() != 0 { return .Request }", """if rx.len() != 0 {
        sample(std.sys.Clock.now(), index, "buffered", rx.len())
        return .Request
    }""")
    source = change(source, "times[index].store(now, .SeqCst)", """times[index].store(now, .SeqCst)
    sample(now, index, "idle", 0)""")
    source = change(source, "if full && should_give_up(listener, index) {", """if full && should_give_up(listener, index) {
            let times = listener.since.view_of()
            let stamp = times[index].load(.SeqCst)
            sample(std.sys.Clock.now(), index, "selected", stamp)""")
    source = change(source, "            return .Expired", """            sample(std.sys.Clock.now(), index, "retire", stamp)
            return .Expired""")
    source = change(source, "if arrived(peer, mut rx)? is .Some(next) { return next }",
                    """if arrived(peer, mut rx)? is .Some(next) {
                if next is .Request { sample(std.sys.Clock.now(), index, "read", rx.len()) }
                return next
            }""", 3)
    if control == "early":
        source = change(source, "CROWD_INTERVAL_NS: u64 = 100000000", "CROWD_INTERVAL_NS: u64 = 10000000")
    path.write_text(source + TRACE)
    if control == "extra":
        path = lib / "listener.blood"
        path.write_text(change(path.read_text(), "pub workers: u16 = 8,", "pub workers: u16 = 9,"))


def build(work: Path, target: str, control=None):
    if (target, control) not in (("hello", None), ("hello", "early"), ("store", None), ("store", "extra")):
        raise ValueError((target, control))
    part = HELLO if target == "hello" else STORE
    work.mkdir(exist_ok=True, parents=True)
    for tree in ("src/blood", part):
        dest = work / tree
        dest.mkdir(parents=True)
        for file in (ROOT / tree).glob("[!.]*.blood"):
            shutil.copy(file, dest)
    (work / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{part}"] }}\n')
    instrument(work / "src/blood", control)
    app = work / part
    path = app / "main.blood"
    source = path.read_text()
    if target == "hello":
        source = change(source, "wire.listen(options, App {})?", """provide { Posix, HostAddress } {
                let budget = wire.RequestBodyBudget.new(options.max_buffered_body_bytes)
                budget.listen_with_addresses(.None, options, App {})?
            }""")
    else:
        example = (ROOT / HELLO / "main.blood").read_text()
        source += "\n" + example[example.index("priv shareable extern service Posix"):example.index("pub fn main()")]
        source = change(source, "wire.listen(wire.ServerOptions { port: port }, app)?", """provide { Posix, HostAddress } {
            let options = wire.ServerOptions { port: port }
            let budget = wire.RequestBodyBudget.new(options.max_buffered_body_bytes)
            budget.listen_with_addresses(.None, options, app)?
        }""")
        package = app / "package.blood"
        package.write_text(change(package.read_text(), '    entry: "store.main"',
                                  '    ffi: Ffi { symbols: ["getpeername"] }\n    entry: "store.main"'))
    path.write_text(source)
    subprocess.run(["blood", "build", "-o", "probe"], cwd=app, check=True, timeout=300)
    return app / "probe"
