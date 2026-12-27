"""Check the connection from the captured bytes to each vector handoff."""
import unittest

from .replay import HERE, audit, projected, records, visits


class Visits(unittest.TestCase):
    def setUp(self):
        self.rows = records(HERE / "first-wait.jsonl")
        self.lines = self.rows[0]["visits"]

    def test_schedules(self):
        proof = projected()
        for label, reverse in (("first", False), ("review", True)):
            for wait in (False, True):
                rows = records(HERE / (label + ("-wait" if wait else "") + ".jsonl"))
                results = audit(rows, reverse, wait, proof)
                for row, cuts in zip(rows, results, strict=True):
                    if wait or row["workers"] == 1:
                        small = not wait and row["arm"] == "defer"
                        for name, capacity in (("fixed", 8192 if small else 24576),
                                               ("chunks", 16370 if small else 32740)):
                            self.assertEqual({c for n, c, _ in cuts[name] if n == 8192}, {capacity})
                    else:
                        self.assertTrue(all(len(v) == 1 for v in cuts.values()))

    def test_shrinking_during_transfer(self):
        self.lines[2] = self.lines[2].replace("8192 24576", "8192 8192")
        with self.assertRaisesRegex(ValueError, "handoff"):
            visits(self.rows[0])

    def test_wrong_return_worker(self):
        self.lines[3] = "returned 65536 1"
        with self.assertRaisesRegex(ValueError, "handler return"):
            visits(self.rows[0])

    def test_missing_park(self):
        del self.lines[1]
        with self.assertRaisesRegex(ValueError, "handoff"):
            visits(self.rows[0])

    def test_forged_complete(self):
        self.lines[1] = self.lines[1][:-1] + "1"
        with self.assertRaisesRegex(ValueError, "incomplete body"):
            visits(self.rows[0])

    def test_missing_return(self):
        self.lines.pop()
        with self.assertRaisesRegex(ValueError, "handler order"):
            visits(self.rows[0])

    def test_trial_mixup(self):
        self.rows[1]["hashes"] = self.rows[0]["hashes"]
        with self.assertRaisesRegex(ValueError, "native digest"):
            audit(self.rows, False, True, projected())

    def test_another_valid_owner_is_indistinguishable(self):
        # A worker can reacquire its own socket. The trace contains no
        # independent witness of the worker that suspended this request.
        original = visits(self.rows[0])
        self.lines[1] = self.lines[1].replace("65536 1 ", "65536 3 ")
        changed = visits(self.rows[0])
        self.assertNotEqual(changed, original)
