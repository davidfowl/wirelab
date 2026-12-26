"""Check that slow_heads and slow_bodies in tests/library reject altered Rattle listeners (#291).

Built with rustc, so these runs carry no native verdict."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import slow_bodies as bodies, slow_heads as slow

HEADS = {
    "keep the worker": (
        "if let Some((slot, ready)) = self.idle {", "if let Some((slot, ready)) = self.idle.filter(|_| false) {", slow.half),
    "forget the bytes so far": (
        "slot.kept.set(std::mem::take(&mut self.kept)); }", "self.kept.pop(); slot.kept.set(std::mem::take(&mut self.kept)); }", slow.splits),
    "read bytes twice": (
        "self.phase.reader.buffer()) { return Ok(()); }",
        "self.phase.reader.buffer()) { self.kept.extend_from_slice(self.phase.reader.buffer()); return Ok(()); }", slow.splits),
    "renew the deadline": (
        "        slot.resume(&mut self.phase.budget);\n        self.phase.saw_byte = true;", "        slot.budget.take();\n        self.phase.saw_byte = true;", slow.deadline),
    "wait for the end of the line before refusing": (
        "        _ => false,\n    })", "        3 => false,\n        _ => true,\n    })", slow.refusals),
    "let a line grow for ever": (
        "    if line + data.len() > message::LINE_WIRE - 2 { return false; }\n", "", slow.refusals),
}
BODIES = {
    "keep the worker": (
        "            if self.phase.reader.buffer().is_empty() {", "            if self.head && self.phase.reader.buffer().is_empty() {", bodies.half),
    "forget part of a chunk line": (
        "pub(super) fn partial(&mut self) -> Vec<u8> { ", "pub(super) fn partial(&mut self) -> Vec<u8> { self.kept.pop(); ", bodies.splits),
    "read the last chunk twice": (
        "            if !self.ending {", "            if self.left == 0 {", bodies.splits),
    "lose the content so far": (
        "slot.keep_upload(room::Upload { head: whole, body,", "slot.keep_upload(room::Upload { head: whole, body: Vec::new(),", bodies.half),
    "count a direct read twice": (
        "        let n = taken?;\n", "        let n = taken?;\n        self.left = self.left.saturating_sub(n);\n", bodies.large),
    "take capacity again": (
        "        if held { return Some(Reservation::resume(available, bytes)); }\n", "", bodies.budget),
    "return capacity early": (
        "                        reservation.keep();\n", "", bodies.budget),
    "ask for the body again": (
        "if upload.is_none() && h.expect", "if h.expect", bodies.expected),
}
CHANGES = [*HEADS.items(), *BODIES.items()]
RUSTC = ["rustc", "--edition=2024", "-A", "warnings", "-O"]


def complaint(change):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for part in ("src", "examples"):
            shutil.copytree(ROOT / "src/rattle" / part, work / part)
        if change:
            old, new, _ = change
            found = [path for path in (work / "src").glob("*.rs") for _ in range(path.read_text().count(old))]
            assert len(found) == 1, f"the original text moved: {old}"
            found[0].write_text(found[0].read_text().replace(old, new))
        subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
        subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib", "examples/hello.rs", "-o", "hello"], cwd=work, check=True)
        command, port = slow.EXAMPLES["rattle"]
        slow.EXAMPLES["rattle"] = [str(work / "hello")], port
        try:
            for tests in (slow, bodies):
                tests.check(only=change and change[2])
        except (AssertionError, OSError) as error:
            return f"{type(error).__name__}: {error}"
        finally:
            slow.EXAMPLES["rattle"] = command, port


error = complaint(None)
assert error is None, error
for name, change in CHANGES:
    error = complaint(change)
    assert error, f"missed: {name}"
    print(f"caught {name}: {error}", flush=True)
