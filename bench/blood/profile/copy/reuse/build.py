"""Build an isolated store with selectable response staging. No shipping edits."""
import argparse
from hashlib import sha256
from pathlib import Path
from subprocess import check_output, run
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[5]
STORE = Path("comparison/boundary/blood")
REVISION = "f75084b4bd7f6e31f87d4142589ff4f4a9b0b627"


def extract(folder):
    # The recorded experiment predates the slow-reader listener changes.
    # Both the control and the benchmark must start from the measured sources.
    sources = check_output(["git", "archive", REVISION, "src/blood/*.blood", f"{STORE}/*.blood"], cwd=ROOT)
    folder.mkdir(parents=True, exist_ok=True)
    run(["tar", "-x", "-C", folder], input=sources, check=True)


def source_digest(folder):
    digest = sha256()
    for path in sorted(folder.rglob("*.blood")):
        digest.update(str(path.relative_to(folder)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def edit(path, old, new):
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"{path.name}: expected one {old!r}")
    path.write_text(source.replace(old, new))


def adapt(folder, stale=False):
    wire = folder / "src/blood"
    store = folder / STORE / "main.blood"
    edit(store, "args.len() > 3", "args.len() > 4")
    anchor = "        wire.listen(options, app)?"
    edit(store, anchor, """        if args.len() == 4 {
            if args[3] == "visit" { options.reuse_mode = 1 }
            else if args[3] == "worker" { options.reuse_mode = 2 }
            else if args[3] != "fresh" { return 2 }
        }
""" + anchor)
    anchor = "        app.items.with"
    edit(store, anchor, """        if std.bytes.eq(req.target.view_of(), b"/capacity") {
            let cap = res.body.cap()
            res.body.push_u64(cap)
            return
        }
""" + anchor)
    edit(wire / "listener.blood", "pub struct ServerOptions {",
         "pub struct ServerOptions {\n    pub reuse_mode: u8 = 0,")
    edit(wire / "room.blood", "priv struct Visit {",
         "priv struct Visit {\n    spare: std.bytes.Bytes = std.bytes.Bytes.new(),")

    # This local belongs to one leaf worker, never to the room or parked guest.
    path = wire / "shutdown.blood"
    anchor = "    if index == 0 { start_watch(listener, options) }"
    edit(path, anchor, "    let spare = std.bytes.Bytes.new()\n" + anchor)
    edit(path, "budget, move guest)", "budget, move guest, mut spare)")
    edit(path, "move guest: Guest) needs", "move guest: Guest, mut spare: std.bytes.Bytes) needs")
    anchor = "    serve_application(guest.peer"
    edit(path, anchor, """    if options.reuse_mode == 2 {
        visit.spare = std.mem.replace<std.bytes.Bytes>(mut spare, std.bytes.Bytes.new())
    }
""" + anchor)
    anchor = "    guest.used = visit.used"
    edit(path, anchor, """    if options.reuse_mode == 2 { spare = move visit.spare }
""" + anchor)

    path = wire / "application.blood"
    anchor = "            let res = Response {}"
    edit(path, anchor, anchor + """
            if options.reuse_mode != 0 {
                res.body = std.mem.replace<std.bytes.Bytes>(mut visit.spare, std.bytes.Bytes.new())
            }""")
    anchor = """                    finish_write(until, flush)?
                    settle(app, mut exchange, .Completed)"""
    recycle = """
                    if options.reuse_mode != 0 && res.body.cap() <= 65536 {
                        res.body.clear()
                        visit.spare = std.mem.replace<std.bytes.Bytes>(mut res.body, std.bytes.Bytes.new())
                    }"""
    if stale:
        recycle = recycle.replace("res.body.clear()", "")
    edit(path, anchor, anchor + recycle)


def build(binary, stale=False):
    with TemporaryDirectory(dir=binary.parent) as tmp:
        folder = Path(tmp)
        extract(folder)
        adapt(folder, stale)
        print("source", source_digest(folder), flush=True)
        (folder / "workspace.blood").write_text('Workspace { members: ["src/blood", "comparison/boundary/blood"] }\n')
        run(["blood", "build", "-o", str(binary)], cwd=folder / STORE, check=True)
        print("binary", sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--stale", action="store_true")
    args = parser.parse_args()
    build(args.binary.resolve(), args.stale)
