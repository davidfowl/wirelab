"""Instrument only disposable copies of the Blood listener and store."""
import argparse
import hashlib
from pathlib import Path
import subprocess

PIN = "a1b4e4adfe96db886d646ab71fc611b3a6f87640"
ROOT = Path(__file__).resolve().parents[4]
STORE = "comparison/boundary/blood"


def edit(path, *changes):
    code = path.read_text()
    for old, new in changes:
        if code.count(old) != 1:
            raise ValueError(f"expected exactly one {old!r} in {path.name}")
        code = code.replace(old, new)
    path.write_text(code)


def observe(tree):
    wire = tree / "src/blood"
    # Leave Guest.called alone. It extends the deadline for partial inputs.
    edit(wire / "room.blood",
         ("    called: u64 = 0,", "    called: u64 = 0,\n    ready_at: u64 = 0,"),
         ("    if !guest.closing { return .Some(move guest) }",
          "    guest.ready_at = std.sys.Clock.now()\n    if !guest.closing { return .Some(move guest) }"),
         ("priv struct Visit {", """priv struct Visit {
    ready_at: u64 = 0,
    trace: str = "",
    worker_at: u64 = 0,"""))
    # Carry the line back through Visit. Only listener callers need Stdio.
    for file in ("listener.blood", "shutdown.blood"):
        source = wire / file
        for line in source.read_text().splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn abandon<",
                                "priv fn end_upload<", "priv fn visit_guest<")):
                edit(source, (line, line.replace("needs { ", "needs { std.sys.Stdio, ")))
    edit(wire / "shutdown.blood",
         ("    guest.used = visit.used", """    if visit.trace.len != 0 { std.sys.Stdio.write_err_bytes(visit.trace) ?? () }
    guest.used = visit.used"""),
         ("let visit = Visit { used: guest.used,",
          "let visit = Visit { worker_at: std.sys.Clock.now(), ready_at: guest.ready_at, used: guest.used,"))
    edit(tree / STORE / "main.blood",
         ("        app.items.with { items => stored(mut items, req, mut res) }", """        res.ask = std.perf.now_ns()
        app.items.with { items =>
            res.got = std.perf.now_ns()
            stored(mut items, req, mut res)
            res.done = std.perf.now_ns()
        }"""),
         ("        res.body.push_bytes(data.view_of())", """        res.copy_start = std.perf.now_ns()
        res.body.push_bytes(data.view_of())
        res.copy_end = std.perf.now_ns()"""))
    # One line after initial delivery, outside the mutex. No output on PUT,
    # retries of a parked write, or the subsequent pipelined GET.
    edit(wire / "application.blood",
         ("pub struct Response {", """pub struct Response {
    pub ask: u64 = 0,
    pub got: u64 = 0,
    pub copy_start: u64 = 0,
    pub copy_end: u64 = 0,
    pub done: u64 = 0,"""),
         ("            let prepared = prepared_reply(chosen)",
          "            let handler = std.sys.Clock.now()\n            let prepared = prepared_reply(chosen)"),
         ("            if status == 0 && res.hints {", """            let returned = std.sys.Clock.now()
            let bytes = res.body.len()
            if status == 0 && res.hints {"""),
         ("                match encoded {", """                let sending = std.sys.Clock.now()
                match encoded {"""),
         ("                if left {", r"""                if i == 0 && res.copy_start != 0 {
                    let sent_at = std.sys.Clock.now()
                    let ready = visit.ready_at
                    let worker = visit.worker_at
                    let ask = res.ask
                    let got = res.got
                    let copy_start = res.copy_start
                    let copy_end = res.copy_end
                    let done = res.done
                    let parked: u64 = if left { 1 } else { 0 }
                    visit.trace = "$index $bytes $began $ready $worker $handler $ask $got $copy_start $copy_end $done $returned $sending $sent_at $parked\n"
                }
                if left {"""))


def separate(tree):
    """Negative control. Same copy under a lock, different locks for these keys."""
    store = tree / STORE / "main.blood"
    # Apply after optional tracing. Keep the lookup and copy identical.
    source = store.read_text()
    start = source.index("        app.items.with")
    operation = source[start:source.index("\n    }", start)]
    odd = operation.replace("\n", "\n    ")
    even = odd.replace("app.items.with", "app.other.with")
    edit(store,
         ("struct Store {", "struct Store {\n    other: std.sync.Mutex<Map<str, std.bytes.Bytes>>,"),
         (operation, f"""        let path = req.target.view_of()
        if path.len > 0 && path[path.len-1] % 2 == 0 {{
    {even}
        }} else {{
    {odd}
        }}"""),
         ("let app = Store { items: std.sync.Mutex.new(move items) }", """let other: Map<str, std.bytes.Bytes> = Map.new()
        let app = Store { items: std.sync.Mutex.new(move items), other: std.sync.Mutex.new(move other) }
        defer { let _ = std.sync.Mutex.into_inner(move app.other) }"""))


def build(tree, traced, split):
    tree.mkdir()
    source = subprocess.check_output(["git", "archive", PIN, "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=source, check=True)
    if traced:
        observe(tree)
    if split:
        separate(tree)
    for command in (["check"], ["lint"], ["build", "-o", "store"]):
        subprocess.run(["blood", *command], cwd=tree / STORE, check=True)
    print(hashlib.sha256((tree / STORE / "store").read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--split", action="store_true")
    args = parser.parse_args()
    build(args.tree.resolve(), args.trace, args.split)
