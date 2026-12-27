"""Check that slow_heads, slow_bodies and slow_replies in tests/library reject altered Blood and Rattle listeners (#291).

Rattle is built with rustc, so these runs carry no native verdict."""
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import outcomes, slow_bodies as bodies, slow_heads as slow, slow_replies as replies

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
REPLIES = {
    "keep the worker": (
        "if slot.holds(total - reply.sent) {", "if false {", replies.stall),
    "send a byte twice": (
        "slot.part(&self.budget);\n                    return Ok(false);",
        "reply.sent -= 1;\n                    slot.part(&self.budget);\n                    return Ok(false);", replies.sips),
    "forget the request behind it": (
        "if reader.buffer().is_empty() { Self::Bare(reader.into_inner()) } else { Self::Buffered(reader) }",
        "Self::Bare(reader.into_inner())", replies.stall),
    "wait for input instead of room": (
        "Stage::Reply(_) => EPOLLOUT }", "Stage::Reply(_) => EPOLLIN }", replies.stall),
    "make no room": (
        "if held > most { self.room.shed(held - most); }", "", replies.crowd),
    "never give the memory back": (
        "self.room.unsent.fetch_sub(upload.unsent as u64, ORDER);", "", replies.many),
}
BLOOD = {
    "keep the worker": (
        "            .None => break,\n        }\n    }\n    if rx.len() != 0 {",
        "            .None => { if rx.len() == 0 || !(poll_before(peer, false, until)?) { break } },\n        }\n    }\n    if rx.len() != 0 {", slow.half),
    "forget the bytes so far": (
        "visit.head.push_bytes(rx.view_of())\n        // Only its deadline ends a request that has begun. It is never\n", "visit.head.push_bytes(rx.view_range(0, rx.len()-1))\n        // Only its deadline ends a request that has begun. It is never\n", slow.splits),
    "renew the deadline": (
        "    visit.until = until\n", "    visit.until = if rx.len() != 0 { deadline(10000) } else { until }\n", slow.deadline),
    "wait for the end of the line before refusing": (
        "else if action != 1 { return false }", "else if action == 3 { return false }", slow.refusals),
    "let a line grow for ever": (
        "    if bytes.len - start > MAX_LINE_BYTES { return false }\n", "", slow.refusals),
}
BLOOD_BODIES = {
    "keep the worker": (
        "if !linger(peer, mut upload, listener)? { return .None }", "let _ = poll_before(peer, false, upload.until)?", bodies.half),
    "forget part of a chunk line": (
        "visit.head.push_bytes(rx.view_of())\n                        visit.until = upload.until",
        "if rx.len() != 0 { visit.head.push_bytes(rx.view_range(0, rx.len()-1)) }\n                        visit.until = upload.until", bodies.splits),
    "read the last chunk twice": (
        "        upload.cursor.complete = true\n        judged = 0", "        judged = 0", bodies.splits),
    "lose the content so far": (
        "                        visit.upload = .Some(move upload)", "                        upload.data.clear()\n                        visit.upload = .Some(move upload)", bodies.half),
    "take capacity again": (
        "(again || budget.try_acquire(charge))", "budget.try_acquire(charge)", bodies.budget),
    "return capacity early": (
        "defer { if held && !parted {", "defer { if held {", bodies.budget),
    "ask for the body again": (
        "if continued && !again {", "if continued {", bodies.expected),
}
# These run the test program that reports how each exchange ends.
BLOOD_REPORTS = {
    "report late": (
        "if guest.head.len() != 0 { busy = true }", "", outcomes.prompt_report),
    "end an upload at a stop": (
        "if !guest.closing && table.ending && guest.upload is .None {", "if !guest.closing && table.ending {", outcomes.stopping_upload),
    "forget the uploads left after the grace period": (
        "    abandon(listener, options, app, control, budget)\n", "", lambda command: outcomes.stopping(command, True)),
}
RUSTC = ["rustc", "--edition=2024", "-A", "warnings", "-O"]


def alter(files, change):
    if change:
        old, new, _ = change
        found = [path for path in files for _ in range(path.read_text().count(old))]
        assert len(found) == 1, f"the original text moved: {old}"
        found[0].write_text(found[0].read_text().replace(old, new))


def rattle(work, change):
    for part in ("src", "examples"):
        shutil.copytree(ROOT / "src/rattle" / part, work / part)
    alter((work / "src").glob("*.rs"), change)
    subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
    for name in ("hello", "store"):
        subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib", f"examples/{name}.rs", "-o", name], cwd=work, check=True)
    return work / "hello"


def blood(work, change, program="examples/blood"):
    for part in ("src/blood", program):
        shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns(".blood"))
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "%s"] }\n' % program)
    alter((work / "src/blood").glob("*.blood"), change)
    subprocess.run(["blood", "build", "-o", "hello"], cwd=work / program, check=True, stdout=subprocess.DEVNULL)
    return work / program / "hello"


SUITES = {"blood": (blood, (slow, bodies), BLOOD | {f"body, {name}": change for name, change in BLOOD_BODIES.items()}), "rattle": (rattle, (slow, bodies, replies), HEADS | {f"body, {name}": change for name, change in BODIES.items()}
               | {f"reply, {name}": change for name, change in REPLIES.items()})}


def complaint(name, change):
    build, suites, _ = SUITES[name]
    with tempfile.TemporaryDirectory() as folder:
        command, port = slow.EXAMPLES[name]
        program = build(Path(folder), change)
        slow.EXAMPLES[name] = [str(program)], port
        store, replies.COMMAND = replies.COMMAND, [str(program.with_name("store"))]
        try:
            for tests in suites:
                tests.check(name, only=change and change[2])
        except (AssertionError, OSError) as error:
            return f"{type(error).__name__}: {error}"
        finally:
            slow.EXAMPLES[name] = command, port
            replies.COMMAND = store


for name in sys.argv[1:] or SUITES:
    error = complaint(name, None)
    assert error is None, error
    for title, change in SUITES[name][2].items():
        error = complaint(name, change)
        assert error, f"missed: {name}, {title}"
        print(f"{name}: caught {title}: {error}", flush=True)

if "blood" in (sys.argv[1:] or SUITES):
    for title, change in ("as it is", None), *BLOOD_REPORTS.items():
        with tempfile.TemporaryDirectory() as folder:
            command = [str(blood(Path(folder), change, "tests/library/blood")), "--outcomes"]
            for run in (change[2],) if change else [one for _, _, one in BLOOD_REPORTS.values()]:
                try:
                    run(command)
                except (AssertionError, OSError, queue.Empty) as error:
                    assert change, error
                    print(f"blood: caught {title}: {type(error).__name__}: {error}", flush=True)
                else:
                    assert not change, f"missed: blood, {title}"
