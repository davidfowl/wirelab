"""Check that slow_heads, slow_bodies, slow_replies, large_replies and shared_replies in tests/library reject altered Blood and Rattle listeners (#291, #297).

Rattle is built with rustc, so these runs carry no native verdict."""
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import large_replies as large, outcomes, shared_replies, slow_bodies as bodies, slow_heads as slow, slow_replies as replies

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
        "room::Stage::Body(body, cursor.pause", "room::Stage::Body(Vec::new(), cursor.pause", bodies.half),
    "count a direct read twice": (
        "        let n = taken?;\n", "        let n = taken?;\n        self.left = self.left.saturating_sub(n);\n", bodies.large),
    "take capacity again": (
        "        if held { return Some(Reservation::resume(available, bytes)); }\n", "", bodies.budget),
    "return capacity early": (
        "    reservation.keep();\n", "", bodies.budget),
    "ask for the body again": (
        "if upload.is_none() && h.expect", "if h.expect", bodies.expected),
}
REPLIES = {
    "keep the worker": (
        "if slot.holds(total) {", "if false {", replies.stall),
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
        "    visit.until = until\n    visit.parked = true\n    .Parked", "    visit.until = if rx.len() != 0 { deadline(10000) } else { until }\n    visit.parked = true\n    .Parked", slow.deadline),
    "wait for the end of the line before refusing": (
        "else if action != 1 { return false }", "else if action == 3 { return false }", slow.refusals),
    "let a line grow for ever": (
        "    if bytes.len - start > MAX_LINE_BYTES { return false }\n", "", slow.refusals),
}
BLOOD_REPLIES = {
    "keep the worker": (
        "                if may_wait(listener, size, most) { return false }\n", "", replies.stall),
    "send a byte twice": (
        "    rest.sent = sent\n", "    rest.sent = if sent > 0 { sent - 1 } else { 0 }\n", replies.sips),
    "forget the request behind it": (
        "    visit.head.push_bytes(rx.view_of())\n}", "}", replies.stall),
    "wait for input instead of room": (
        "if is_sending(guest) { space } else { news } }", "news }", replies.stall),
    "make no room": (
        "    while excess != 0 {", "    while false {", replies.crowd),
    "never give the memory back": (
        "            take_back(full, size)\n", "", replies.many),
    "keep nothing of a stored value": (
        "if shared is .Some(value) { copy_shared(value, mut res.body) }", "", replies.stall),
    "count nothing for a stored value": (
        "size += shared_size(value)", "size += 0", replies.crowd),
}
BLOOD_STAYS = {
    "never put the connection back": (
        "    gather_strays(listener, options, mut state)\n    let now", "    let now", large.in_turn),
    "put it back without watching it": (
        "if guest.astray { come_back(listener, move guest) } else { put_back(", "if false { come_back(listener, move guest) } else { put_back(", large.in_turn),
    "stay when nobody else is free": (
        "if !visit.large || listener.room.free.load(.SeqCst) <= 1 || is_full(listener) { return false }", "if !visit.large { return false }", large.room_for_others,
        "const STAY_NS: u64 = 5000000", "const STAY_NS: u64 = 5000000000"),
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
    "charge our delay to an upload": (
        "            if again { upload.until = visit.until }\n", "", outcomes.late_upload),
    "end an upload at a stop": (
        "if !guest.closing && table.ending && guest.upload is .None { begin_close(listener, mut guest, options, now) }",
        "if !guest.closing && table.ending { begin_close(listener, mut guest, options, now) }", outcomes.stopping_upload),
    "forget the uploads left after the grace period": (
        "    abandon(listener, options, app, control, budget)\n", "", lambda command: outcomes.stopping(command, True)),
    "send stored content beside another body": (
        "if shared is .Some(_) && mixes_content(res) { status = 500 }\n", "\n", lambda command: shared_replies.check("blood", command[:1])),
    "end a reply at a stop": (
        "if !again && control is .Some(stop) && stop.is_stopping() { return }\n        let req", "if control is .Some(stop) && stop.is_stopping() { return }\n        let req", outcomes.stopping_reply),
}
# These run the test program whose handler keeps its content.
RATTLE_SHARED = {
    "send stored content beside another body": (
        "        if self.stream.is_some() && !self.body.is_empty() { return None; }\n", ""),
    "trust the write timeout after a 103": (
        "if hinted.is_some() || h.mode", "if h.mode"),
}
RUSTC = ["rustc", "--edition=2024", "-A", "warnings", "-O"]


def alter(files, change):
    if change:
        files, edits = list(files), change[:2] + change[3:]
        for old, new in zip(edits[::2], edits[1::2]):
            found = [path for path in files for _ in range(path.read_text().count(old))]
            assert len(found) == 1, f"the original text moved: {old}"
            found[0].write_text(found[0].read_text().replace(old, new))


def rattle(work, change, *programs):
    for part in ("src", "examples", "checks"):
        shutil.copytree(ROOT / "src/rattle" / part, work / part)
    alter((work / "src").glob("*.rs"), change)
    subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
    programs = programs or ("examples/hello.rs", "examples/store.rs")
    for program in programs:
        subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib", program, "-o", Path(program).stem], cwd=work, check=True)
    return work / Path(programs[0]).stem


STORE = "comparison/boundary/blood"


def blood(work, change, program="examples/blood"):
    for part in ("src/blood", STORE, program):
        shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns(".blood"))
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "%s", "%s"] }\n' % (STORE, program))
    alter((work / "src/blood").glob("*.blood"), change)
    subprocess.run(["blood", "build", "-o", "hello"], cwd=work / program, check=True, stdout=subprocess.DEVNULL)
    if program == "examples/blood":
        subprocess.run(["blood", "build", "-o", work / program / "store"], cwd=work / STORE, check=True, stdout=subprocess.DEVNULL)
    return work / program / "hello"


SUITES = {"blood": (blood, (slow, bodies, replies, large), BLOOD | {f"body, {name}": change for name, change in BLOOD_BODIES.items()}
              | {f"reply, {name}": change for name, change in BLOOD_REPLIES.items()}
              | {f"stay, {name}": change for name, change in BLOOD_STAYS.items()}), "rattle": (rattle, (slow, bodies, replies, large), HEADS | {f"body, {name}": change for name, change in BODIES.items()}
               | {f"reply, {name}": change for name, change in REPLIES.items()})}


def complaint(name, change):
    build, suites, _ = SUITES[name]
    with tempfile.TemporaryDirectory() as folder:
        command, port = slow.EXAMPLES[name]
        program = build(Path(folder), change)
        slow.EXAMPLES[name] = [str(program)], port
        store, replies.STORES[name] = replies.STORES[name], ([str(program.with_name("store"))], replies.STORES[name][1])
        try:
            for tests in suites:
                tests.check(name, only=change and change[2])
        except (AssertionError, OSError) as error:
            return f"{type(error).__name__}: {error}"
        finally:
            slow.EXAMPLES[name] = command, port
            replies.STORES[name] = store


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
            for run in (change[2],) if change else [outcomes.prompt_report, *(one for _, _, one in BLOOD_REPORTS.values())]:
                try:
                    run(command)
                except (AssertionError, OSError, queue.Empty) as error:
                    assert change, error
                    print(f"blood: caught {title}: {type(error).__name__}: {error}", flush=True)
                else:
                    assert not change, f"missed: blood, {title}"

if "rattle" in (sys.argv[1:] or SUITES):
    for title, change in ("as it is", None), *RATTLE_SHARED.items():
        with tempfile.TemporaryDirectory() as folder:
            command = [str(rattle(Path(folder), change, "checks/handler.rs")), "--shared"]
            try:
                shared_replies.check("rattle", command)
            except (AssertionError, OSError) as error:
                assert change, error
                print(f"rattle: caught {title}: {type(error).__name__}: {error}", flush=True)
            else:
                assert not change, f"missed: rattle, {title}"
