"""Offline consistency checks for the two write categories."""
from itertools import product
from unittest import TestCase

import run


LARGE = (1, 65536, 8, 1, True)
SMALL = (0, 3, 0, 4, False)


def counts(calls, suspended=0, migrated=0, reused=0, both=0):
    return dict(calls=calls, suspended=suspended, awaits=suspended,
                migrated=migrated, reused=reused, reusedMigrated=both, errors=0)


def sample(case):
    index, size, delay, connections, pooled = case
    requests = connections * 16
    stats = dict(head=counts(requests), body=counts(requests if size == 65536 else 0))
    return dict(round=index, pooled=pooled,
                hashes={"Probe.dll": "a" * 64, "Http11.dll": "b" * 64},
                observed=dict(size=size, delayMs=delay, connections=connections, rounds=16,
                              requests=requests, handlers=requests, clientElapsedMs=200.5,
                              p99Ms=15.25, cpuMs=20, peakBytes=2**25,
                              allocatedBytes=2**18, stats=stats))


class WritePool(TestCase):
    def test_synchronous(self):
        for case in product(range(4), (3, 65536), (0, 8), (1, 4), (False, True)):
            with self.subTest(case=case):
                run.verify(sample(case), case)

    def test_schedule(self):
        for key, bad in (("round", 0), ("round", True), ("pooled", False), ("pooled", 1)):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                run.verify({**sample(LARGE), key: bad}, LARGE)
        for key, bad in (("size", 3), ("delayMs", 0), ("connections", True), ("rounds", 15),
                         ("handlers", 15), ("requests", 17)):
            row = sample(LARGE)
            row["observed"][key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                run.verify(row, LARGE)

    def test_measurements(self):
        for key, bad in (("clientElapsedMs", 0), ("clientElapsedMs", float("inf")),
                         ("p99Ms", -1), ("p99Ms", float("nan")), ("p99Ms", 201),
                         ("cpuMs", -1), ("cpuMs", float("inf")), ("peakBytes", 0),
                         ("peakBytes", True), ("allocatedBytes", -1), ("allocatedBytes", 1.5)):
            row = sample(LARGE)
            row["observed"][key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                run.verify(row, LARGE)

    def test_build_hashes(self):
        for name in ("Probe.dll", "Http11.dll"):
            for bad in ("a" * 63, "g" * 64):
                row = sample(LARGE)
                row["hashes"][name] = bad
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    run.verify(row, LARGE)

    def test_missing_counters(self):
        for name in ("head", "body"):
            row = sample(SMALL)
            stats = row["observed"]["stats"]
            del stats[name]["errors"]
            with self.subTest(name=name), self.assertRaises(ValueError):
                run.verify(row, SMALL)
            del stats[name]
            with self.subTest(missing=name), self.assertRaises(ValueError):
                run.verify(row, SMALL)

    def test_call_counts(self):
        for case, name, calls in ((SMALL, "body", 1), (SMALL, "head", 63),
                                  (LARGE, "body", 0), (LARGE, "head", 17)):
            row = sample(case)
            row["observed"]["stats"][name]["calls"] = calls
            with self.subTest(case=case, name=name), self.assertRaises(ValueError):
                run.verify(row, case)

    def test_suspension_and_overlap(self):
        # Four suspended writes, three migrations and two reused references
        # require at least one joint event, and allow at most two.
        for name in ("head", "body"):
            row = sample(LARGE)
            stats = row["observed"]["stats"]
            valid = counts(16, suspended=4, migrated=3, reused=2, both=1)
            stats[name] = valid
            run.verify(row, LARGE)
            for key, bad in (("awaits", 3), ("awaits", 5), ("errors", 1),
                             ("reusedMigrated", 0), ("reusedMigrated", 3),
                             ("migrated", -1), ("reusedMigrated", True)):
                stats[name] = {**valid, key: bad}
                with self.subTest(name=name, key=key, bad=bad), self.assertRaises(ValueError):
                    run.verify(row, LARGE)
            for bad in (counts(16, suspended=17), counts(16, migrated=1), counts(16, reused=1)):
                stats[name] = bad
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    run.verify(row, LARGE)

    def test_shared_reference_history(self):
        row = sample(LARGE)
        stats = row["observed"]["stats"]
        # A body may reuse a reference first observed on a head.
        stats["head"] = counts(16, suspended=1)
        stats["body"] = counts(16, suspended=1, migrated=1, reused=1, both=1)
        run.verify(row, LARGE)
        stats["head"]["reused"] = 1
        with self.assertRaises(ValueError):
            run.verify(row, LARGE)

    def test_default_builder(self):
        row = sample(SMALL)
        head = counts(64, suspended=2, migrated=1)
        row["observed"]["stats"]["head"] = head
        run.verify(row, SMALL)
        head["reused"] = 1
        with self.assertRaises(ValueError):
            run.verify(row, SMALL)
