"""Trace the first await_head after each nonempty store reply in a disposable build."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile

from tests.interop import server
from ...slow_replies.dispatch.build import ROOT, STORE, edit
from ..after_large import PIN
from ..build import change, digest


def instrument(wire):
    # Emit one complete line per event when the visit finishes. Neither
    # stay nor the following reads write to stderr.
    for file in ("listener.blood", "shutdown.blood"):
        path = wire / file
        for line in path.read_text().splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn abandon<",
                                "priv fn end_upload<", "priv fn visit_guest<")):
                edit(path, (line, line.replace("needs { ", "needs { std.sys.Stdio, ")))
    edit(wire / "room.blood",
         ("priv linear struct Visit {", """priv linear struct Visit {
    reply_bytes: u64 = 0,
    polls: u64 = 0,
    readable: u64 = 0,
    events: Vec<str> = [],"""))
    wait = "        match (try std.sys.Poll.wait(mut nest, mut events, .Some(end - now))) {"
    edit(wire / "idle.blood",
         (wait, "        visit.polls += 1\n" + wait),
         ("    visit.stayed += std.sys.Clock.now() - began", """    visit.stayed += std.sys.Clock.now() - began
    if count != 0 { visit.readable = 1 }"""))
    edit(wire / "application.blood",
         ("                let encoded = encode_response(mut tx, mut tail, output", """                visit.reply_bytes = output.body.len()
                let encoded = encode_response(mut tx, mut tail, output"""),
         ("            let next = await_head", """            visit.polls = 0
            visit.readable = 0
            let previous_stay = visit.stayed
            let next = await_head"""),
         ("            if next != .Request { return }", r"""            if i != first && visit.reply_bytes != 0 {
                let bytes = visit.reply_bytes
                let polls = visit.polls
                let elapsed = visit.stayed - previous_stay
                let ready = visit.readable
                let parked = if next == .Parked { visit.head.len() } else { 0 }
                visit.events.push("$bytes $polls $elapsed $ready $parked\n")
            }
            if next != .Request { return }"""))
    edit(wire / "shutdown.blood",
         ("    guest.used = visit.used", """    for i in 0..visit.events.len() {
        std.sys.Stdio.write_err_bytes(visit.events[i]) ?? ()
    }
    guest.used = visit.used"""))


def build(out, policy):
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        source = subprocess.check_output(["git", "archive", PIN, "*.blood"], cwd=ROOT)
        subprocess.run(["tar", "-xC", tree], input=source, check=True)
        wire = tree / "src/blood"
        change(wire, "copy" if policy == "shift" else policy)
        instrument(wire)
        if policy == "shift":
            edit(wire / "idle.blood", ("LARGE_REPLY_BYTES: u64 = 32768", "LARGE_REPLY_BYTES: u64 = 32769"))
        for command in (["check"], ["lint"], ["build", "-o", "store"]):
            subprocess.run(["blood", *command], cwd=tree / STORE, check=True)
        shutil.copy(tree / STORE / "store", out)
    print(PIN, policy, digest(out), flush=True)


@contextmanager
def capture(command, port):
    """Call events() after exit for [body bytes, polls, stay ns, ready, parked head bytes]."""
    rows = []
    with TemporaryFile() as sink:
        with server(command, port, stderr=sink) as proc:
            yield proc, lambda: rows
        sink.seek(0)
        for line in sink:
            fields = line.split()
            if len(fields) != 5 or not line.endswith(b"\n") or not all(f.isdigit() for f in fields):
                raise ValueError("invalid stay diagnostic")
            rows.append(list(map(int, fields)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--shift", action="store_true", help="build only the one-byte threshold mutation")
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    for name in ("shift",) if args.shift else ("copy", "spare", "rounded"):
        build(args.directory.resolve() / name, name)
