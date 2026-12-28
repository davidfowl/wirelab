"""Check a watch confirming a notice for an idle peer on the other watch."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from ..check_window import boundary
from ..queue_build import spacing, switch

HERE = Path(__file__).resolve().parent
ORIGINAL = "447d193f7412ddb7e663d589c9ef7b2350d4748721d6a5d347701a87a03b282d"

# A synthetic clock avoids dependence on kernel wakeup order. One waiting
# client, two occupied places, no departures or claims throughout.
CASES = """
priv fn prepare(dir: view Directory) {
    publish_in(dir, 0, 1, 0, 10000000)
    publish_in(dir, 1, 1, 0, 20000000)
    assert GRACE_NS == 50000000
    assert reserve_turn(dir, 0, 1, 200000000, 0, true) == NEVER
    assert reserve_turn(dir, 1, 1, 250000000, 0, true) == NEVER
}

priv fn stable(dir: view Directory) {
    prepare(dir)
    // The original peer is still oldest. Its owner can now act.
    assert reserve_turn(dir, 0, 1, 250000001, 0, true) == 0
}

priv fn changed(dir: view Directory) {
    prepare(dir)
    // The first peer starts work. The second is now oldest. Publishing
    // NEVER leaves epoch unchanged, exactly as in the worker handoff.
    publish_in(dir, 0, 1, 0, NEVER)
    assert history(dir) == 0
    assert reserve_turn(dir, 1, 1, 250000001, 0, true) == NEVER
    assert reserve_turn(dir, 1, 1, 300000000, 0, true) == NEVER
    assert reserve_turn(dir, 1, 1, 300000001, 0, true) == 0
}

test "same oldest" {
    let group = directory(2, 2)
    defer close_directory(move group)
    group.with { dir => stable(dir) }
}

test "new oldest" {
    let group = directory(2, 2)
    defer close_directory(move group)
    group.with { dir => changed(dir) }
}
"""


def extract(source):
    def pinned(name):
        return subprocess.check_output(["git", "show", f"{spacing.BASE}:src/blood/{name}.blood"],
                                       cwd=spacing.ROOT, text=True)

    idle = pinned("idle")
    room = switch(pinned("room"), same=True, trace=False)
    constants = [line for line in (idle + "\n" + room).splitlines()
                 if line.startswith(("priv const CROWD_INTERVAL_NS:", "priv const QUIET_NS:",
                                     "priv const GRACE_NS:", "priv const NEVER:", "priv const ACCEPT_BATCH:"))]
    parts = [*constants,
             idle[idle.index("priv fn claimed_by("):idle.index("priv fn patience(")],
             boundary.function(idle, "patience"),
             *(boundary.function(room, name) for name in ("protected_wait", "retirement_budget")),
             source[:source.index("priv fn publish_slot(")],
             source[source.index("pub fn close_directory("):source.index("pub fn listen_part")],
             source[source.index("priv fn elect("):source.index("priv fn finish_turn(")],
             CASES]
    return "\n".join(parts)


def run(source, extra=""):
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        package = spacing.ROOT / "src/blood/package.blood"
        (dest / "package.blood").write_bytes(package.read_bytes())
        (dest / "turn.blood").write_text(extract(source) + extra)
        result = subprocess.run(["blood", "test", "--engine", "native", "--release"],
                                cwd=tmp, text=True, capture_output=True, timeout=90)
        return result.returncode, result.stdout + result.stderr


class Confirmation(unittest.TestCase):
    def setUp(self):
        data = (HERE / "directory.blood.in").read_bytes()
        self.assertEqual(sha256(data).hexdigest(), ORIGINAL)
        self.source = data.decode()

    def test_reproduce_foreign_confirmation(self):
        status, log = run(self.source)
        self.assertEqual(status, 1, log)
        self.assertIn("executed=2 passed=1 failed=1", log)
        first_choice = "assert reserve_turn(dir, 1, 1, 250000001, 0, true) == NEVER"
        lines = extract(self.source).splitlines()
        [position] = [i for i, line in enumerate(lines, 1) if line.strip() == first_choice]
        self.assertIn(f"assertion_failed in wire:changed at turn.blood:{position}", log)

    def test_new_oldest_gets_fresh_grace(self):
        from .fixed import fix
        status, log = run(fix(self.source))
        self.assertEqual(status, 0, log)
        self.assertIn("executed=2 passed=2 failed=0", log)

    def test_last_waiter(self):
        from .fixed import fix
        from .reservation import guard
        source = fix(self.source)
        result = guard("listener.room.table.with { table => try table.vacant.pop() }")
        extra = "\n" + boundary.function(source, "finish_turn") + "\n" + boundary.function(result, "may_take")
        extra += """
priv fn vacant(dir: view Directory) {
    assert may_take(dir)
    stable(dir)
    // A worker leaves during the other watch's last poll.
    publish_in(dir, 1, 1, 0, 0)
    assert !may_take(dir)
    finish_turn(dir, false)
    assert may_take(dir)
}

test "last waiter" {
    let group = directory(2, 2)
    defer close_directory(move group)
    group.with { dir => vacant(dir) }
}
"""
        status, log = run(source, extra)
        self.assertEqual(status, 0, log)
        self.assertIn("executed=3 passed=3 failed=0", log)
        status, log = run(source, extra.replace("!turn.reserved", "true"))
        self.assertEqual(status, 1, log)
        self.assertIn("executed=3 passed=2 failed=1", log)
        self.assertIn("assertion_failed in wire:vacant", log)
