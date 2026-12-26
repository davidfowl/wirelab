"""Check that tests.library.quiet_connections rejects altered Rattle listeners (#270).

Built with rustc, so these runs carry no native verdict."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import quiet_connections as quiet

ROOM = "src/room.rs"
CHANGES = {
    "forget the requests already served": (
        "used: slot.used.get(), began", "used: 0, began", quiet.quota),
    "leave expiry to the workers": (
        "                else { self.close(guest, now); }", "                else { guest.deadline = NEVER; }", quiet.no_worker_needed),
    "close a request that waits for a worker": (
        "if readable(&guest.socket) { guest.deadline = NEVER; guest.since = NEVER; }\n                else { self.close(guest, now); }",
        "self.close(guest, now);", quiet.late_worker),
    "charge our delay to the client": (
        "budget.as_ref().is_some_and(|it| it.remaining() == 0)", "false", quiet.late_worker),
    "give up a client whose request waits": (
        "if readable(&guest.socket) { guest.since = NEVER; continue; }", "", quiet.full_and_waiting),
    "keep the worker": (
        "                slot.part(&self.budget);\n            }\n            break Err(error);",
        "                continue;\n            }\n            break Err(error);", quiet.many),
}
RUSTC = ["rustc", "--edition=2024", "-A", "warnings", "-O"]


def complaint(change):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for part in ("src", "examples"):
            shutil.copytree(ROOT / "src/rattle" / part, work / part)
        if change:
            old, new, _ = change
            text = (work / ROOM).read_text()
            assert text.count(old) == 1, f"the original text moved: {old}"
            (work / ROOM).write_text(text.replace(old, new))
        subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
        subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib", "examples/hello.rs", "-o", "hello"], cwd=work, check=True)
        command, port = quiet.EXAMPLES["rattle"]
        quiet.EXAMPLES["rattle"] = [str(work / "hello")], port
        try:
            quiet.check(only=change and change[2])
        except (AssertionError, OSError) as error:
            return f"{type(error).__name__}: {error}"
        finally:
            quiet.EXAMPLES["rattle"] = command, port


error = complaint(None)
assert error is None, error
for name, change in CHANGES.items():
    error = complaint(change)
    assert error, f"missed: {name}"
    print(f"caught {name}: {error}", flush=True)
