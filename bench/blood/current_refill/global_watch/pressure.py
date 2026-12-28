"""Try a dedicated, lazy listener registration on each full watch."""
from argparse import ArgumentParser
from pathlib import Path

from ..switch_build import change


def reuse(src):
    src = change(src, "priv linear struct Watch {", """priv linear struct Watch {
    pressure: Option<std.sys.Poller> = .None,
    reports: Vec<std.sys.PollEvent> = [],""")
    src = change(src, "        unlisten(listener, mut state)\n        hand_back(listener)",
                 "        release_pressure(mut state)\n        unlisten(listener, mut state)\n        hand_back(listener)")
    src = change(src, "    let Watch { poll, due, .. } = move watch",
                 "    release_pressure(mut watch)\n    let Watch { poll, due, .. } = move watch")
    src = change(src, "priv fn coordinated(listener: Acceptor, mut table: Table",
                 "priv fn coordinated(listener: Acceptor, mut state: Watch, mut table: Table")
    src = change(src, "coordinated(listener, mut table, now)", "coordinated(listener, mut state, mut table, now)")
    src = change(src, "let queued = has_queued_peer(listener)", "let queued = waiting_peer(listener, mut state)")
    src = change(src, "|| !has_queued_peer(listener) { return }",
                 "|| !waiting_peer(listener, mut state) { return }")
    return src + Path(__file__).with_suffix(".blood.in").read_text()


if __name__ == "__main__":
    from .build import build
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--public", action="store_true")
    args = parser.parse_args()
    build(args.out.resolve(), guarded=True, public=args.public, pressure=True)
