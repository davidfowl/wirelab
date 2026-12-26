"""Use the same Blood executable for both waits. Only disposable copies change."""
import argparse
from hashlib import sha256
from pathlib import Path

from ...clock.probe import HELLO, change, compile_example, prepare
from ..build import ROOT


def instrument(source):
    source = change(source, "-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock }",
                    "-> Next needs { std.sys.Net, std.sys.Poll, std.sys.Clock, std.sys.Stdio }", 2)
    source = change(source, "should_give_up(listener: Acceptor, index: u64)",
                    "should_give_up(listener: Acceptor, index: u64, mut sample: IdleSample)")
    source = change(source, "    if now - mine < patience(listener.moved.load(.SeqCst), now)",
                    """    let moved = listener.moved.load(.SeqCst)
    let ordinary = patience(moved, now)
    let threshold = if moved >= mine && ordinary == CROWD_INTERVAL_NS {
        listener.window_ns
    } else { ordinary }
    let early = now - mine < threshold
    if listener.logging {
        sample = IdleSample { mine, now, moved, threshold, early }
    }
    if early""")
    source = change(source, """        let chosen = full && should_give_up(listener, index)
        if chosen && !noticed {
            noticed = true""", """        let sample = IdleSample {}
        let chosen = full && should_give_up(listener, index, mut sample)
        if listener.logging && full && !chosen { log_idle(sample, index, 0) }
        if chosen && !noticed {
            if listener.logging { log_idle(sample, index, 1) }
            noticed = true""")
    # No logging between the second successful choice and the final read.
    source = change(source, """            if arrived(peer, mut rx)? is .Some(next) { return next }
            return .Expired""", """            if arrived(peer, mut rx)? is .Some(next) {
                if listener.logging { log_idle(sample, index, 2) }
                return next
            }
            if listener.logging { log_idle(sample, index, 3) }
            return .Expired""")
    return source + r"""
priv struct IdleSample {
    mine: u64 = 0,
    now: u64 = 0,
    moved: u64 = 0,
    threshold: u64 = 0,
    early: bool = false,
}

priv fn log_idle(sample: IdleSample, index: u64, stage: u64) needs { std.sys.Stdio } {
    let mine = sample.mine
    let now = sample.now
    let moved = sample.moved
    let threshold = sample.threshold
    let early = if sample.early { 1u64 } else { 0u64 }
    std.sys.Stdio.write_out("$index $mine $now $moved $threshold $early $stage\n") ?? ()
}
"""


def prepare_runtime(work):
    prepare(work, ROOT)
    lib = work / "src/blood"
    app = work / HELLO / "main.blood"
    path = lib / "listener.blood"
    path.write_text(change(path.read_text(), "pub struct ServerOptions {", """pub struct ServerOptions {
    pub window_ms: u16 = 100,
    pub logging: bool = false,"""))
    path = lib / "shutdown.blood"
    source = change(path.read_text(), "priv struct Acceptor {", """priv struct Acceptor {
    window_ns: u64,
    logging: bool,""")
    path.write_text(change(source, "        addresses: move addresses,", """        addresses: move addresses,
        window_ns: options.window_ms.to_u64() * 1000000,
        logging: options.logging,"""))
    path = lib / "idle.blood"
    path.write_text(instrument(path.read_text()))
    # Reserve the example's second argument for this experiment. The
    # address cap stays disabled, just as in the two separate builds.
    source = change(app.read_text(), "options.max_connections_per_address = std.num.parse_u16",
                    "options.window_ms = std.num.parse_u16")
    app.write_text(change(source, "        let .Some(app) = wire.project", r"""        if args.len() != 3 { return 2 }
        let mode = std.num.parse_u16(args[2]) catch {
            std.Malformed { .. } => return 2,
            std.Overflow {} => return 2,
        }
        let ms = options.window_ms
        if (ms != 100 && ms != 700) || mode > 1 { return 2 }
        options.logging = mode == 1
        std.sys.Stdio.write_out("policy $ms $mode\n")?
        let .Some(app) = wire.project"""))


def build(work):
    prepare_runtime(work)
    return compile_example(work)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    print(sha256(build(args.work).read_bytes()).hexdigest())
