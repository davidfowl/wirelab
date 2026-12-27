"""Check that tests.library.quiet_connections rejects altered listeners (#270).

Rattle is built with rustc here, so these runs carry no native verdict."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import quiet_connections as quiet

ROOM = "src/room.rs"
RATTLE = {
    "forget the requests already served": (
        "used: slot.used.get(), began", "used: 0, began", quiet.quota),
    "leave expiry to the workers": (
        "                    let begun = !guest.kept.is_empty();\n                    self.close(guest, now);", "                    let begun = !guest.kept.is_empty();\n                    guest.deadline = NEVER;", quiet.no_worker_needed),
    "close a request that waits for a worker": (
        "if readable(&guest.socket, 0) { guest.deadline = NEVER; guest.since = NEVER; }", "if false {}", quiet.late_worker),
    "charge our delay to the client": (
        "!late && !self.over && budget.as_ref().is_some_and(|it| it.remaining() == 0)", "false", quiet.late_worker),
    "give up a client whose request waits": (
        "if readable(&guest.socket, 0) { guest.since = NEVER; continue; }", "", quiet.full_and_waiting),
    "keep the worker": (
        "                slot.part(&self.budget);\n            }\n            break Err(error);",
        "                continue;\n            }\n            break Err(error);", quiet.many),
}
RUSTC = ["rustc", "--edition=2024", "-A", "warnings", "-O"]
PAUSE = ("    let now = std.sys.Clock.now()\n    let place = guest.place\n    let (again, call)",
         "    let from = std.sys.Clock.now()\n    while std.sys.Clock.now() - from < 20000000 {}\n"
         "    let now = std.sys.Clock.now()\n    let place = guest.place\n    let (again, call)")
BLOOD = {
    "forget the requests already served": ("shutdown", "used: guest.used, began", "used: 0, began", quiet.quota),
    "keep the watch for a free worker": (
        "room", "since != offered && listener.room.free.load(.SeqCst) > 0 && offer_watch", "offer_watch", quiet.no_worker_needed),
    "watch before the queue is empty": ("shutdown", "match (take_job(listener)) {", "match (Option<Guest>.None) {", quiet.last_worker),
    "keep the worker": (
        "idle", "    if arrived(peer, mut rx)? is .Some(next) { return next }\n",
        "    while std.sys.Clock.now() < until { if arrived(peer, mut rx)? is .Some(next) { return next } }\n", quiet.many),
    # A request can arrive after a worker's last look and before it returns
    # the connection. The pause makes that common. The test must still pass.
    "return a connection slowly": ("room", *PAUSE, quiet.next_request),
    "return a connection slowly and forget its request": (
        "room", *PAUSE, "        table.news[place] = true\n        return .None", "        return .None", quiet.next_request),
}


def blood(work, change):
    """Build the example against a changed library."""
    for part in ("src/blood", "examples/blood"):
        shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns(".blood"))
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
    if change:
        file = work / f"src/blood/{change[0]}.blood"
        text, edits = file.read_text(), change[1:-1]
        for old, new in zip(edits[::2], edits[1::2]):
            assert text.count(old) == 1, f"the original text moved: {old}"
            text = text.replace(old, new)
        file.write_text(text)
    subprocess.run(["blood", "build", "-o", "hello"], cwd=work / "examples/blood", check=True, stdout=subprocess.DEVNULL)
    return lambda port, *limit: [str(work / "examples/blood/hello"), port, *(["0", *limit] if limit else [])]


def rattle(work, change):
    for part in ("src", "checks", "examples"):
        shutil.copytree(ROOT / "src/rattle" / part, work / part)
    if change:
        old, new, _ = change
        text = (work / ROOM).read_text()
        assert text.count(old) == 1, f"the original text moved: {old}"
        (work / ROOM).write_text(text.replace(old, new))
    subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
    subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "handler"], cwd=work, check=True)
    return lambda port, *limit: [str(work / "handler"), "--occupied", port, *limit]


def complaint(name, build, change):
    with tempfile.TemporaryDirectory() as folder:
        original, quiet.COMMANDS[name] = quiet.COMMANDS[name], build(Path(folder), change)
        try:
            quiet.check(name, only=change and change[-1])
        except (AssertionError, OSError) as error:
            return f"{type(error).__name__}: {error}"
        finally:
            quiet.COMMANDS[name] = original


SUITES = {"blood": (blood, BLOOD), "rattle": (rattle, RATTLE)}
for name in sys.argv[1:] or SUITES:
    build, changes = SUITES[name]
    error = complaint(name, build, None)
    assert error is None, error
    for title, change in changes.items():
        error = complaint(name, build, change)
        if title == "return a connection slowly":
            assert error is None, error
            print(f"{name}: passed {title}", flush=True)
            continue
        assert error, f"missed: {title}"
        print(f"{name}: caught {title}: {error}", flush=True)
