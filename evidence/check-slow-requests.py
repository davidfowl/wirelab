"""Check that slow_heads, slow_bodies, slow_replies, large_replies, shared_replies, pieces and received in tests/library reject altered Blood and Rattle listeners (#291, #297).

Rattle is built with rustc, so these runs carry no native verdict."""
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import large_replies as large, outcomes, pieces, received, shared_replies, slow_bodies as bodies, slow_heads as slow, slow_replies as replies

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
        "let expects = upload.is_none() && h.expect", "let expects = h.expect", bodies.expected),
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
        "if held > most { self.room.shed(); }", "", replies.crowd),
    # The sleep lets the other workers count their replies first, as they can on a busy machine.
    "make room for the replies of others again": (
        "        let mut inside = self.inside.lock().unwrap();\n        while self.unsent.load(ORDER) > self.rules.unsent as u64 {\n",
        "        let mut excess = self.unsent.load(ORDER).saturating_sub(self.rules.unsent as u64);\n"
        "        std::thread::sleep(Duration::from_millis(100));\n"
        "        let mut inside = self.inside.lock().unwrap();\n        while excess != 0 {\n            excess = excess.saturating_sub(6 << 20);\n", replies.crowd),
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
        "    rest.sent = sent\n    rest.started", "    rest.sent = if sent > 0 { sent - 1 } else { 0 }\n    rest.started", replies.sips),
    "forget the request behind it": (
        "    visit.head.push_bytes(rx.view_of())\n}", "}", replies.stall),
    "wait for input instead of room": (
        "if is_sending(guest) { space } else { news } }", "news }", replies.stall),
    "make no room": (
        "    while full {", "    while false {", replies.crowd),
    "make room for the replies of others again": (
        "    while full {", "    let excess = if full { held - most } else { 0 }\n    let soon = deadline(20)\n"
        "    while full && std.sys.Clock.now() < soon {}\n    while excess != 0 {\n        excess = if excess > 6291456 { excess - 6291456 } else { 0 }",
        replies.crowd, "if listener.room.unsent.load(.SeqCst) > most {", "if true {"),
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
        "if continued && !again && !forwarding {", "if continued && !forwarding {", bodies.expected),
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
# The same programs make replies one piece at a time.
RATTLE_PIECES = {
    "keep the worker": (
        "Some(Content::Stream(..)))) {", "Some(Content::Stream(..) | Content::Pieces(..)))) {"),
    "end the reply with the first piece": (
        "pieces.end = Some(std::mem::take(&mut envelope.end));", "pieces.end = Some(envelope.end.clone());"),
    "send a piece again": (
        "            envelope.end.clear();\n            self.body.clear();\n", "            envelope.end.clear();\n"),
    "send more than the length": (
        "            if outbound::stream_fits(*left, size) != 1 { return Err(io::ErrorKind::InvalidInput.into()); }\n            *left -= size;",
        "            *left = left.saturating_sub(size);"),
    "send less than the length": (
        "            if !more && *left != 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }\n", ""),
    "ask again after an empty piece": (
        "        if more && size == 0 { return Err(io::ErrorKind::InvalidData.into()); }\n", ""),
    "send the head before the first piece": (
        "if envelope.as_mut().is_some_and(|it| response.turn(it).is_err()) { envelope = None; }", ""),
}
BLOOD_PIECES = {
    "keep the worker": (
        "req.request, mut rest, mut exchange.partial, until, listener, index", "req.request, mut rest, mut exchange.partial, until, .None, index"),
    "end the reply with the first piece": (
        "if flow.done { rest.tail.push_bytes", "if flow.done || flow.made == size { rest.tail.push_bytes"),
    "send a piece again": (
        "    rest.body.clear()\n", ""),
    "send more than the length": (
        "!stream_fits(left, size) || ", "", "flow.left = .Some(left - size)", "flow.left = .Some(if left > size { left - size } else { 0 })",
        "step == .Last && size != left", "step == .Last && size < left"),
    "send less than the length": (
        " || (step == .Last && size != left)", ""),
    "ask again after an empty piece": (
        " || (step == .More && size == 0)", ""),
    "lose what the handler kept": (
        "state: std.mem.replace<std.bytes.Bytes>(mut source.state, std.bytes.Bytes.new())", "state: std.bytes.Bytes.new()"),
    "forget a reply that failed": (
        "if !next_part(app, req.request, mut rest, mut tail) { status = 500 }", "if !next_part(app, req.request, mut rest, mut tail) { return }"),
}
# The same programs take uploads one piece at a time.
RATTLE_RECEIVED = {
    "keep the worker": (
        "let mut source = Intake::body(payload, idle, partial);\n                let mut piece", "let mut source = Intake::body(payload, None, partial);\n                let mut piece",
        received.slow_bodies.half),
    "wait for a full piece": (
        "(self.left == 0 || !source.holds()) { break; }", "false { break; }", received.live),
    "wait for the next chunk before handing one over": (
        "(self.left == 0 || !source.holds()) { break; }", "!source.holds() { break; }", received.live),
    "wait for the rest of a chunk before handing over a part": (
        "(self.left == 0 || !source.holds()) { break; }", "self.left == 0 { break; }", received.live),
    "forget part of a chunk line": (
        "take, cursor.pause(source.partial())", "take, cursor.pause(Vec::new())", received.slow_bodies.splits),
    "call a cut upload whole": (
        "trailers: cursor.trailers() }) {", "trailers: Some(&Vec::new()) }) {", received.slow_bodies.refusals),
    "lose the trailers": (
        "trailers: cursor.trailers() }) {", "trailers: cursor.trailers().map(|_| &NOTHING) }) {", received.whole,
        "/// Content of an upload that has arrived", "static NOTHING: Fields = Vec::new();\n/// Content of an upload that has arrived"),
    "keep the connection after an early answer": (
        "let close = outbound::request_close(close, input.is_complete()) != 0;", "let close = close;", received.live),
    "take content beside an upload": (
        "if !buffer && response.body.is_empty() && let", "if !buffer && let", received.misuse),
    "let the reply ask for the upload again": (
        "                if response.needs_upload() {\n                    return self.reject(reader.get_mut(), \"500 Internal Server Error\");\n                }\n            }\n",
        "                if response.needs_upload() { response.stream = None; }\n            }\n", received.misuse),
}
BLOOD_RECEIVED = {
    "keep the worker": (
        "mut res, mut exchange, listener, index)?) {", "mut res, mut exchange, .None, index)?) {", received.slow_bodies.half),
    "wait for a full piece": (
        "                if most != 0 && upload.data.len() != 0 { return .Some(PIECE_READY) }\n", "", received.live),
    "give a piece twice": (
        "    upload.data = std.bytes.Bytes.new()\n    replied\n", "    replied\n", received.slow_bodies.splits),
    "lose what the handler kept": (
        "    upload.taking = .Some(move state)\n", "    upload.taking = .Some(std.bytes.Bytes.new())\n", received.slow_bodies.splits),
    "call every piece the last": (
        "        let last = upload.ended\n", "        let last = true\n", received.slow_bodies.refusals),
    "call an upload whole before its trailers": (
        "        let last = upload.ended\n        if !upload.ended {",
        "        let last = upload.ended || upload.cursor.complete\n        if !last {", received.slow_bodies.splits),
    "keep the connection after an early answer": (
        "req.close = request_close(req.close, complete) }", "let _ = complete }", received.live),
    "take content beside an upload": (
        "                    if receiving is .Some(_) && mixes_content(res) { status = 500 }\n", "", received.misuse),
    "let the reply ask for the upload again": (
        "if res.receive is .Some(_) || (received && res.duplex_mode) { status = 500 }", "", received.misuse),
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
        except (AssertionError, OSError, queue.Empty) as error:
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
            except (AssertionError, OSError, queue.Empty) as error:
                assert change, error
                print(f"rattle: caught {title}: {type(error).__name__}: {error}", flush=True)
            else:
                assert not change, f"missed: rattle, {title}"

for name, build, program, option, changes in (
    ("blood", blood, "tests/library/blood", "--pieces", BLOOD_PIECES), ("rattle", rattle, "checks/handler.rs", "--shared", RATTLE_PIECES)):
    if name not in (sys.argv[1:] or SUITES):
        continue
    for title, change in ("as it is", None), *changes.items():
        # Every string here is part of an edit. alter skips the third, a test elsewhere.
        change = change and (*change[:2], None, *change[2:])
        with tempfile.TemporaryDirectory() as folder:
            command = [str(build(Path(folder), change, program)), option]
            try:
                pieces.check(name, command)
                # The client sees a closed connection either way. Only the report tells them apart.
                outcomes.group([command[0], "--outcomes"], [outcomes.EMPTY_PIECE])
            except (AssertionError, OSError, queue.Empty) as error:
                assert change, error
                print(f"{name}: caught {title}: {type(error).__name__}: {str(error)[:200]}", flush=True)
            else:
                assert not change, f"missed: {name}, {title}"

for name, build, program, changes in (
    ("blood", blood, "tests/library/blood", BLOOD_RECEIVED), ("rattle", rattle, "checks/handler.rs", RATTLE_RECEIVED)):
    if name not in (sys.argv[1:] or SUITES):
        continue
    for title, change in ("as it is", None), *changes.items():
        with tempfile.TemporaryDirectory() as folder:
            command = [str(build(Path(folder), change, program)), "--receive"]
            try:
                received.check(name, command, only=change and change[2])
            except (AssertionError, OSError) as error:
                assert change, error
                print(f"{name}: caught {title}: {type(error).__name__}: {str(error)[:200]}", flush=True)
            else:
                assert not change, f"missed: {name}, {title}"
