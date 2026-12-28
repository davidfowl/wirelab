"""Give each table one lazy discard buffer for nonblocking close sweeps."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import prefix_mirror
from ..switch_build import change

FIELD = "    discard: std.bytes.Bytes = std.bytes.Bytes.new(),"
READ = "let more = match (try std.sys.Net.recv_upto(guest.peer, mut discard, IO_BLOCK_BYTES)) {"


def reuse(src):
    before, rest = src.split("priv fn sweep(")
    body, tail = rest.split("priv fn begin_close(")
    before = change(before, "priv struct Table {", "priv struct Table {\n" + FIELD)
    body = change(body, "    let discard = std.bytes.Bytes.new()\n", "")
    body = change(body, "        discard.clear()\n        " + READ,
                  """        let received = try std.sys.Net.recv_upto(guest.peer, mut table.discard, IO_BLOCK_BYTES)
        // No path, including a parked guest, retains a logical payload.
        table.discard.clear()
        if table.discard.cap() > IO_BLOCK_BYTES { table.discard = std.bytes.Bytes.new() }
        let more = match move received {""")
    return before + "priv fn sweep(" + body + "priv fn begin_close(" + tail


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    original = prefix_mirror.skip
    with patch.object(prefix_mirror, "skip", lambda src: reuse(original(src))):
        prefix_mirror.compile_host(args.binary, args.example)
