"""Observer controls for Rattle idle retirement. No server or compiler needed."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tests.server.admission.rattle_timing import (
    EarlyRetirement, ExtraAdmission, SLOTS, admission, clients, events, MS, stamp,
)

# Two workers can write in the opposite order to their sampled timestamps.
MARK = 10
END = MARK + clients.IDLE_MS * MS
TRACE = """1 0 accept 1234
2 0 enter 0
3 0 idle 0
4 0 read 0
11 1 accept 5678
10 0 idle 0
"""


class Timeline(TestCase):
    def parse(self, text):
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "server.log"
            log.write_text(text)
            return events(log)

    def test_exact_boundary_and_worker_reuse(self):
        rows = self.parse(TRACE + f"{END} 0 retire {MARK}\n{END+1} 0 leave 0\n"
                          f"{END+2} 1 enter 0\n{END+3} 0 accept 9999\n")
        self.assertEqual(stamp(rows[1234], "retire"), END)
        self.assertEqual(stamp(rows[9999], "accept"), END + 3)

    def test_early(self):
        with self.assertRaises(EarlyRetirement):
            self.parse(TRACE + f"{END-1} 0 retire {MARK}\n")

    def test_read_or_new_wait_after_selection(self):
        for extra in ("12 0 read 0\n", "12 0 read 0\n13 0 idle 0\n"):
            with self.subTest(extra=extra), self.assertRaisesRegex(AssertionError, "active peer"):
                self.parse(TRACE + extra + f"{END} 0 retire {MARK}\n")

    def test_pending_accept_does_not_take_a_slot(self):
        text = "".join(f"{2*i} {i} accept {1000+i}\n{2*i+1} {i} enter 0\n"
                       for i in range(SLOTS))
        pending = text + f"{2*SLOTS} {SLOTS} accept 2000\n"
        self.parse(pending)
        with self.assertRaises(ExtraAdmission):
            self.parse(pending + f"{2*SLOTS+1} {SLOTS} enter 0\n")

    def test_every_existing_owner_must_be_accounted_for(self):
        held = "".join(f"1 {i} accept {2000+i}\n2 {i} enter 0\n3 {i} read 0\n"
                       for i in range(2, SLOTS + 1))
        peers = self.parse(TRACE + held + f"{END} 0 retire {MARK}\n{END+1} 0 leave 0\n"
                           f"{END+2} 1 enter 0\n{END+3} 1 read 0\n")
        expected = set(peers) - {5678}
        args = expected, 1234, 5678, peers[1234][-2]
        admission(peers, *args)
        peers.pop(2002)
        with self.assertRaises(AssertionError):
            admission(peers, *args)
