import unittest

from .replay import HERE, audit, counts, records


class Launch(unittest.TestCase):
    def setUp(self):
        self.rows = records(HERE / "first.jsonl")
        self.detached = next(r for r in self.rows if r["mode"] == "detached")

    def test_both_orders(self):
        for name, reverse in (("first", False), ("review", True)):
            results = audit(records(HERE / (name + ".jsonl")), reverse)
            self.assertEqual(results, {
                ("stored", 0, True): 4, ("captured", 0, True): 4,
                ("detached", 1, True): 4, ("held", 1, True): 4, ("omit", 1, False): 4,
            })

    def test_cannot_replace_capacity_verdict(self):
        self.detached["status"] = 0
        with self.assertRaisesRegex(ValueError, "first verdict"):
            counts(self.detached)

    def test_wrong_publication_context(self):
        marker = next(e for e in self.detached["events"] if e["kind"] == "broadcast")
        marker["local"] = True
        with self.assertRaisesRegex(ValueError, "context"):
            counts(self.detached)

    def test_worker_escaped(self):
        marker = next(e for e in self.detached["events"] if e["kind"] == "attempt" and e["slot"] == 1)
        marker["owner"] = False
        with self.assertRaisesRegex(ValueError, "thread"):
            counts(self.detached)

    def test_duplicate_worker_with_same_count(self):
        attempts = [e for e in self.detached["events"] if e["kind"] == "attempt"]
        attempts[-1]["slot"] = attempts[1]["slot"]
        with self.assertRaisesRegex(ValueError, "slot"):
            counts(self.detached)

    def test_follower_in_place_of_first(self):
        row = next(r for r in self.rows if r["mode"] == "held")
        first, follower = (next(e for e in row["events"] if e["kind"] == "attempt" and e["slot"] == i)
                           for i in (0, 1))
        first["slot"], follower["slot"] = 1, 0
        with self.assertRaisesRegex(ValueError, "before release"):
            counts(row)

    def test_drop_one(self):
        self.detached["events"].pop()
        self.detached["final"] -= 1
        with self.assertRaisesRegex(ValueError, "incomplete"):
            counts(self.detached)

    def test_aggregate_before_registration(self):
        events = self.rows[0]["events"]
        events[0], events[4] = events[4], events[0]
        with self.assertRaisesRegex(ValueError, "setup"):
            counts(self.rows[0])

    def test_binary_swap(self):
        self.rows[1]["sha256"] = self.detached["sha256"]
        with self.assertRaisesRegex(ValueError, "binary changed"):
            audit(self.rows)

    def test_early_pool_can_pass(self):
        # TLC's NoEarly counterexample. The count alone is insensitive
        # to a broadcast on the pool if it posts every follower in time.
        row = self.detached
        events = row["events"]
        events.append(events.pop(next(i for i, e in enumerate(events) if e["kind"] == "drained")))
        row.update(first=4, status=0)
        self.assertEqual(counts(row), (4, 4, 4))
