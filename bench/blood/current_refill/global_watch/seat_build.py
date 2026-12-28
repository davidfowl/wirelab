"""Add peer port and observed EOF to the guarded turnover diagnostic only."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from unittest.mock import patch

from . import build, marks, turnover_build
from ..switch_build import change


def observe(root, src):
    src = turnover_build.observe(root, src)
    # Use the existing address provider, with the per-address cap still zero.
    src = change(src, """part: u64) needs { std.sys.Stdio, std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks } fails { std.sys.IoError } {
    provide { NoPeerAddress } {""",
                 """part: u64) needs { std.sys.Stdio, std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks, PeerAddress } fails { std.sys.IoError } {""")
    src = change(src, "        serve_forever(move listener, options, app, budget)\n    }\n}",
                 "        serve_forever(move listener, options, app, budget)\n}")
    src = change(src, "    watch_id: u64 = 0,", """    remote: u64 = 0,
    previous_eof: u64 = 0,
    watch_id: u64 = 0,""")
    src = change(src, "    freed: Vec<u64>,", "    freed: Vec<u64>,\n    eof_at: Vec<u64>,")
    src = change(src, "        freed: Vec.filled<u64>(count, 0),",
                 "        freed: Vec.filled<u64>(count, 0),\n        eof_at: Vec.filled<u64>(count, 0),")
    src = change(src, "        let watched = try watch(mut state.poll, peer, place)",
                 """        let remote = match PeerAddress.lookup(peer) {
            .Some(.V4 { port, .. }) => port.to_u64(),
            .Some(.V6 { port, .. }) => port.to_u64(),
            .None => 0,
        }
        let watched = try watch(mut state.poll, peer, place)""")
    src = change(src, "            guest.previous = table.previous[place]", """            guest.remote = remote
            guest.previous_eof = table.eof_at[place]
            table.eof_at[place] = 0
            guest.previous = table.previous[place]""")
    before, body = src.split("priv fn sweep(")
    body, after = body.split("priv fn begin_close(")
    body = change(body, "            .Ok(n) => n != 0,", """            .Ok(n) => {
                if n == 0 { table.eof_at[guest.place] = std.sys.Clock.now() }
                n != 0
            },""")
    path = root / "src/blood/shutdown.blood"
    path.write_text(change(path.read_text(), '        std.sys.Stdio.write_out("$part $previous',
                           '''        let remote = guest.remote
        let eof = guest.previous_eof
        std.sys.Stdio.write_out("$remote $eof $part $previous'''))
    return before + "priv fn sweep(" + body + "priv fn begin_close(" + after


def compile_host(binary):
    # Reuse the preimage's own POSIX getpeername layer in the executable.
    source = subprocess.check_output(["git", "show", f"{build.spacing.BASE}:examples/blood/main.blood"],
                                     cwd=build.spacing.ROOT, text=True)
    _, provider = source.split("priv shareable extern service Posix")
    provider, _ = provider.split("pub fn main()")
    host = change(build.example(), "    let result = try wire.listen_part", """    provide { HostAddress } {
        let result = try wire.listen_part""")
    host = change(host, "    assert result is .Ok(_)", "        assert result is .Ok(_)\n    }")
    host = change(host, "provide { std.sys.Host, std.tasks.PoolTasks }",
                  "provide { std.sys.Host, std.tasks.PoolTasks, Posix }")
    example = "priv shareable extern service Posix" + provider + host
    output = marks.output

    def add_service(text):
        marked = output(text)
        if text == example:
            return change(marked, "std.tasks.Tasks } {", "std.tasks.Tasks, Posix } {")
        return marked

    with patch.object(marks, "marks", observe), patch.object(build, "example", return_value=example), \
            patch.object(marks, "output", add_service):
        build.build(binary.resolve(), guarded=True, public=True, marked=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    compile_host(parser.parse_args().binary)
