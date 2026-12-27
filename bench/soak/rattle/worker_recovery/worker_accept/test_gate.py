"""Controls for the first wake, the held waves and published admission."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import port_check, replay, wake


class Gate(TestCase):
    def setUp(self):
        self.pins = {key: f"{i:064x}" for i, key in enumerate(replay.APPS)}
        self.rows = [dict(arm=arm, hashes=self.pins, leaders=[[0, 0], [63, 61]], reverse=False)
                     for arm in replay.GATES]
        self.probe = dict(arm="narrow", sha256=self.pins["narrow_hold"],
                          threads=[[0, 2, 11], [1, 3, 21], [2, 23, 31], [3, 33, 41]],
                          connect_us=[10, 20, 30, 40], roles=["wait", "last", "wait", "wait"])

    def check(self):
        return wake.check(self.probe, "narrow", self.pins["narrow_hold"])

    def test_handover_context(self):
        self.assertEqual(port_check.edits("active_return/active"), port_check.edits("worker_accept/port"))
        # Context comparison alone cannot catch a misplaced hunk.
        # Run port_check for complete pinned source equality on a git checkout.

    def test_insufficient_wake(self):
        self.assertEqual(self.check(), [2, 2, 3, 4])
        self.probe["threads"][2][1] = 30
        with self.assertRaisesRegex(ValueError, "first polls"):
            self.check()

    def test_woke_one_early(self):
        self.probe["threads"][2][1] = 19
        with self.assertRaisesRegex(ValueError, "first polls"):
            self.check()

    def test_same_poll_count_despite_later_entry(self):
        # Timing within one interval is not a wake count or latency bound.
        self.probe["threads"][0][1] += 4
        self.assertEqual(self.check(), [2, 2, 3, 4])

    def test_not_blocked_before_next(self):
        self.probe["threads"][1][2] = 30
        with self.assertRaisesRegex(ValueError, "trace order"):
            self.check()

    def test_thread_read_wrong_marker(self):
        self.probe["threads"][2][0] = 3
        with self.assertRaisesRegex(ValueError, "trace order"):
            self.check()

    def test_parse(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "calls.worker")
            start = "10.000003 epoll_wait(3, [{events=EPOLLIN}], 1, -1) = 1\n"
            marker = '10.000201 read(5, "GET /hold?3 HTTP/1.1", 20) = 20\n'
            path.write_text(start + marker)
            self.assertEqual(wake.first_polls([path]), [[3, 10000003, 10000201]])
            path.write_text(start + marker * 2)
            with self.assertRaises(ValueError):
                wake.first_polls([path])

    def test_wrong_blocked_binary(self):
        self.probe["sha256"] = self.pins["port_hold"]
        with self.assertRaisesRegex(ValueError, "barrier identity"):
            self.check()

    def test_missing_or_duplicate_leaders(self):
        for role in ("wait", "last"):
            self.probe["roles"] = [role] * 4
            with self.assertRaisesRegex(ValueError, "one leader"):
                self.check()

    def test_capacity(self):
        replay.barriers(self.rows, self.pins, False)
        self.rows[-1]["leaders"][1].pop()
        with self.assertRaisesRegex(ValueError, "leaders"):
            replay.barriers(self.rows, self.pins, False)

    def test_identity(self):
        rows = deepcopy(self.rows)
        rows[0]["hashes"]["narrow"] = self.pins["port"]
        with self.assertRaisesRegex(ValueError, "barrier identity"):
            replay.barriers(rows, self.pins, False)

    def test_order(self):
        with self.assertRaisesRegex(ValueError, "barrier identity"):
            replay.barriers(self.rows, self.pins, True)

    def test_transfer(self):
        rows = replay.records(Path(replay.handover.__file__).with_name("samples.jsonl"))
        row = next(r for r in rows if r["case"] == "spare")
        replay.handover.check(row, "spare")
        row["clients"]["3"] = "o"
        with self.assertRaises(ValueError):
            replay.handover.check(row, "spare")
