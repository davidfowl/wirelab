"""Use the existing sleep handshake immediately on an empty watchdog turn."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import prefix_mirror
from ..switch_build import change


def park(src):
    head, rest = src.split("priv fn guard_open(")
    body, tail = rest.split("priv fn offer_watch(")
    body = change(body, "    let quiet: u64 = 0\n    let last: u64 = 0\n", "")
    body = change(body, """        // A few turns without a new visit before going to sleep.
        quiet = if since == last { quiet + 1 } else { 0 }
        last = since
        if quiet > 4 && since == 0 {""", """        // No watchdog timer while a worker holds the watch.
        // Publish sleep before checking for a concurrent handoff or stop.
        if since == 0 {""")
    body = change(body, "            quiet = 0\n", "")
    return head + "priv fn guard_open(" + body + "priv fn offer_watch(" + tail


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    original = prefix_mirror.skip
    with patch.object(prefix_mirror, "skip", lambda src: park(original(src))):
        prefix_mirror.compile_host(args.binary, args.example)
