"""Check that tests.library.quiet_connections rejects altered listeners (#270).

Rattle is built with rustc here, so these runs carry no native verdict."""
from pathlib import Path
import re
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
        "self.patience = PROMPT_NANOS;\n        let first", "self.patience = u64::MAX;\n        let first", quiet.many),
    "lose a read that a pause of the process ended": (
        "src/phase.rs", "io::ErrorKind::Interrupted && self.armed != 0 => self.read_error = None,", "io::ErrorKind::Interrupted && false => {}", quiet.paused),
    # The value is right, so only the number of calls shows it (#367).
    "set a read timeout that the socket has": (
        "src/phase.rs", "if self.armed != wait {", "{", quiet.timeout_calls),
    "set a write timeout that the socket has": (
        "src/lib.rs", "if *armed != nanos {", "{", quiet.timeout_calls),
    "forget the timeouts with the connection": (
        "timers: slot.timers.take(), over", "timers: Timers::default(), over", quiet.timeout_calls),
}
# These stay invisible until a client is slow, so a unit test compares what
# the server believes with what the kernel says (#367).
TIMEOUTS = {
    "believe a timeout that an upload changed": (
        "src/lib.rs", "armed = Timers::default(); }", "}"),
    "forget the timeouts when a connection waits": (
        ROOM, "timers: slot.timers.take(), over", "timers: Timers::default(), over"),
    "do not note the timeout of the wait": (
        "src/lib.rs", "armed.read = head.phase.armed;\n                        slot", "slot"),
}
RUSTC = ["rustc", "--edition=2024", "-A", "warnings", "-O"]
PAUSE = ("    let now = std.sys.Clock.now()\n    let place = guest.place\n    let (again, call)",
         "    let from = std.sys.Clock.now()\n    while std.sys.Clock.now() - from < 20000000 {}\n"
         "    let now = std.sys.Clock.now()\n    let place = guest.place\n    let (again, call)")
BLOOD = {
    "forget the requests already served": ("shutdown", "used: guest.used, began", "used: 0, began", quiet.quota),
    "keep the watch for a free worker": (
        "room", "since != offered && listener.room.free.load(.SeqCst) > 0 && offer_watch", "offer_watch", quiet.no_worker_needed),
    "watch before the queue is empty": ("shutdown", "match (take_job(listener)) {", "match (Step.Again) {", quiet.last_worker),
    "keep the worker": (
        "idle", "            .None => break,\n        }\n    }\n    if rx.len() != 0 {",
        "            .None => { if !poll_before(peer, false, until)? { break } },\n        }\n    }\n    if rx.len() != 0 {", quiet.many),
    "leave the rest of a batch with the watchdog": (
        "room", "    while pop_due(mut state) is .Some(guest) {\n        let_go(mut state, mut guest)",
        "    while false && pop_due(mut state) is .Some(guest) {\n        let_go(mut state, mut guest)", quiet.same_batch),
    # A request can arrive after a worker's last look and before it returns
    # the connection. The pause makes that common. The test must still pass.
    "return a connection slowly": ("room", *PAUSE, quiet.next_request),
    "return a connection slowly and forget its request": (
        "room", *PAUSE, "        if news { table.news[place] = true }\n", "", quiet.next_request),
}

# #436. Time runs out at one exact byte of a reply.
CUTS = {
    "cut a reply that went out late but whole": ("src/outcomes.rs", "!self.whole.get() && ", ""),
    "take every part of a reply for its last": ("src/lib.rs", "if !unsent && reply.response.finished(&reply.envelope) {", "if !unsent {"),
    "take every byte of a stream for its last": ("src/lib.rs", "if next == Some(0) { self.output", "if next.is_some() { self.output"),
}
DRIP = ROOM, "room.now().saturating_sub(self.sat).max(LATE_LEAST)", "u64::MAX"


def blood(work, change):
    """Build the test program against a changed library."""
    for part in ("src/blood", "tests/library/blood"):
        shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns(".blood"))
    (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
    if change:
        file = work / f"src/blood/{change[0]}.blood"
        text, edits = file.read_text(), change[1:-1]
        for old, new in zip(edits[::2], edits[1::2]):
            assert text.count(old) == 1, f"the original text moved: {old}"
            text = text.replace(old, new)
        file.write_text(text)
    subprocess.run(["blood", "build", "-o", "hello"], cwd=work / "tests/library/blood", check=True, stdout=subprocess.DEVNULL)
    return lambda port, *limit: [str(work / "tests/library/blood/hello"), "--occupied", port, *limit]


def rattle(work, change):
    for part in ("src", "checks", "examples"):
        shutil.copytree(ROOT / "src/rattle" / part, work / part)
    if change:
        *other, old, new, _ = change
        file = work / (other[0] if other else ROOM)
        text = file.read_text()
        assert text.count(old) == 1, f"the original text moved: {old}"
        file.write_text(text.replace(old, new))
    subprocess.run([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], cwd=work, check=True)
    subprocess.run([*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "handler"], cwd=work, check=True)
    return lambda port, *limit: [str(work / "handler"), "--occupied", port, *limit]


REMEMBERS = "a_waiting_connection_keeps_the_timeouts_it_has"
DRIPS = "a_dripping_head_gets_its_time_once"
ENDS = "a_reply_that_is_out_in_time_is_not_cut"
COMPLAINTS = {REMEMBERS: "closed before ", DRIPS: "a head with a limit of ", ENDS: "cut at the wrong byte, "}


def unit_result(test, run):
    """A different panic cannot count as catching the deliberately changed program."""
    lines = run.stdout.splitlines()
    if lines.count("running 1 test") != 1:
        raise AssertionError(f"{test}: expected one test, exit {run.returncode}")
    if run.returncode == 0:
        if f"test room::{test} ... ok" not in lines:
            raise AssertionError(f"{test}: missing individual pass")
        return None
    # RC8 lost the name and reason to StopIteration on an unexpected failure.
    # Report only the locations in the test source, never arbitrary child output.
    sites = re.findall(r"panicked at (src/[a-z_]+[.]rs:[0-9]+:[0-9]+)", run.stdout + "\n" + run.stderr)
    expected = [line for line in lines if line.startswith(COMPLAINTS[test])]
    if (run.returncode == 101 and len(expected) == 1
            and f"test room::{test} ... FAILED" in lines
            and (run.stdout + run.stderr).count("panicked at ") == 1):
        return COMPLAINTS[test].strip()
    raise AssertionError(f"{test}: unexpected exit {run.returncode}, panic sites {sites}")


def unit(test, change):
    """Run one unit test. Returns its complaint."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        shutil.copytree(ROOT / "src/rattle/src", work / "src")
        if change:
            file, old, new = change
            text = (work / file).read_text()
            assert text.count(old) == 1, f"the original text moved: {old}"
            (work / file).write_text(text.replace(old, new))
        subprocess.run([*RUSTC, "--test", "src/lib.rs", "-o", "tests"], cwd=work, check=True)
        print(f"rattle: running {test}", flush=True)
        run = subprocess.run([work / "tests", "--exact", f"room::{test}"],
                             capture_output=True, text=True, timeout=60)
        return unit_result(test, run)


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


def main():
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
        if name == "rattle":
            for test in (REMEMBERS, DRIPS, ENDS):
                assert (error := unit(test, None)) is None, error
            for title, (test, change) in {**{title: (REMEMBERS, it) for title, it in TIMEOUTS.items()},
                                          **{title: (ENDS, it) for title, it in CUTS.items()},
                                          "give a late head its whole time again": (DRIPS, DRIP)}.items():
                error = unit(test, change)
                assert error, f"missed: {title}"
                print(f"rattle: caught {title}: {error}", flush=True)


if __name__ == "__main__":
    main()
