"""Disposable public Blood example with a per-acceptor worker queue probe."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, pressure, public, scratch
from ..switch_build import change

WATCH = "36dbaadb8be86224c3d9db676c2be42f45ced559d87ddf8ee36c08a6041307d6"
WORKER = "32fa47ce471da7f564b90009b9f219f17f64883e539937bd68b40549478ebdb4"
FIELD = "worker_probe: std.sync.Mutex<WorkerProbe> = std.sync.Mutex.new(WorkerProbe {}),"


def idle(src):
    return change(src, "if claim_live(held, now) || !has_queued_peer(listener)",
                  "if claim_live(held, now) || !worker_waiting(listener)")


def room(src):
    src = change(src, """priv fn hand_back(listener: Acceptor) needs { std.sys.Net } {
    let current = listener.socket.with { fd => std.mem.replace(mut fd, .None) }""",
                 """priv fn hand_back(listener: Acceptor) needs { std.sys.Net, std.sys.Poll } {
    let current = listener.socket.with { fd =>
        listener.worker_probe.with { probe => release_worker_probe(mut probe) }
        std.mem.replace(mut fd, .None)
    }""")
    return src + "\n" + Path(__file__).with_suffix(".blood.in").read_text()


def shutdown(src):
    src = change(src, "priv struct Acceptor {", "priv struct Acceptor {\n    " + FIELD)
    return change(src, "priv fn Acceptor.release(move listener: Acceptor) needs { std.sys.Net } {",
                  """priv fn Acceptor.release(move listener: Acceptor) needs { std.sys.Net, std.sys.Poll } {
    let probe = std.sync.Mutex.into_inner(move listener.worker_probe)
    release_worker_probe(mut probe)""")


def compile_example(binary):
    # Reuse the isolated watch build. Replace both receive-scratch transforms
    # with our idle and shutdown edits, leaving receive storage unchanged.
    reuse = pressure.reuse
    with patch.object(pressure, "reuse", lambda src: room(reuse(src))), \
            patch.object(scratch, "idle", idle), patch.object(scratch, "workers", shutdown):
        build.build(binary.resolve(), guarded=True, pressure=True, public=True, scratch=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--build", type=Path)
    action.add_argument("--binary", type=Path)
    parser.add_argument("--watch", action="store_true", help="compare the pinned watch-only example")
    parser.add_argument("--split", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.build:
        if args.split or args.reverse or args.watch:
            parser.error("--build only takes the destination")
        compile_example(args.build)
    else:
        if args.reverse and not args.split:
            parser.error("--reverse requires --split")
        digest = WATCH if args.watch else WORKER
        if args.binary:
            with public.hosts(args.binary, digest) as apps:
                result = (public.capture(apps, args.split, args.reverse, digest)
                          if args.split else public.gates(apps))
        elif args.split:
            result = public.dispatch.replay(args.split, args.reverse, public.pins(digest))
        else:
            parser.error("provide a build destination, binary or split capture")
        raise SystemExit(result)
