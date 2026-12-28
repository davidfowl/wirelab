from copy import deepcopy
import unittest

from . import allocations as a


def sockets(peers):
    return dict(listening=1, established=peers, other=0, duplicates=0)


def sample(total):
    return dict(before=sockets(0), after=sockets(0), gc=dict(allocated=total, collections=[1, 0, 0]))


def row(batch, groups, arm):
    # The same fixed allocation per GET. Only the per-connection cost differs.
    total = 2000 * 400 + 4 * groups * (120 if arm == "clear" else 100)
    return dict(batch=batch, groups=groups, arm=arm, slots=1024, peers=4,
                warm=dict(checked=2000, peak=sockets(4)), checked=2000, peak=sockets(4),
                idle=sample(800), start=sample(1000), end=sample(1000 + total))


class Allocations(unittest.TestCase):
    def setUp(self):
        self.pins = {f"{arm}/host/{f}": "a" * 64 for arm in a.ARMS for f in a.FILES}
        self.pins["clear/host/Http11.dll"] = "b" * 64
        self.rows = [row(*case) for case in a.schedule()]

    def test_matched_costs(self):
        a.validate(self.pins, self.rows, self.pins)
        self.assertEqual(len(self.rows), 8)
        self.assertEqual([(r["groups"], r["arm"]) for r in self.rows[:4]],
                         [(r["groups"], r["arm"]) for r in self.rows[:3:-1]])
        for batch in (1, 2):
            self.assertEqual(a.per_connection(self.rows, batch, "stock"), 100)
            self.assertEqual(a.per_connection(self.rows, batch, "clear"), 120)
        self.assertEqual(a.delta(self.rows[0], "idle", "start"), 200)

    def test_bad_data(self):
        for name, change in (
            ("missing launch", lambda r: r.pop()),
            ("different workload", lambda r: r[0].update(groups=2)),
            ("warmup skipped", lambda r: r[1]["warm"].update(checked=0)),
            ("incomplete", lambda r: r[2].update(checked=1999)),
            ("late peer", lambda r: r[3]["end"]["after"].update(established=1)),
            ("lost peer", lambda r: r[4]["peak"].update(established=3)),
            ("allocator reset", lambda r: r[5]["start"]["gc"].update(allocated=1)),
            ("GC reset", lambda r: r[6]["end"]["gc"].update(collections=[0, 0, 0])),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                change(rows)
                a.validate(self.pins, rows)

    def test_different_binaries(self):
        for path in ("clear/host/Store.dll", "stock/host/Http11.dll"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                a.validate(self.pins | {path: "f" * 64}, self.rows, self.pins)
