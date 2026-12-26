"""The listener borrows the socket only after the client has queued every GET."""
import json
from pathlib import Path
from unittest import TestCase

from .replay import checked, check_listener, compare


def archive():
    with Path(__file__).with_name("first.jsonl").open() as file:
        return list(map(json.loads, file))


class ColdStart(TestCase):
    def test_full_series(self):
        samples = list(checked(archive()))
        self.assertEqual(len(samples), 540)
        for queued in (1, 128):
            for reader in ("overlap", "separate"):
                for key in ("front", "reply", "wait", "total", "last", "allocated"):
                    direct, prepared, decisions = compare(samples, queued, reader, key)
                    self.assertEqual(sum(decisions), 6)
                    for middle, tail in (direct, prepared):
                        self.assertLessEqual(middle, tail)

    def test_duplicate_measurement_with_new_index(self):
        for side in ("prep", "target"):
            rows = archive()
            rows[1][side] = rows[0][side]
            with self.subTest(side), self.assertRaisesRegex(ValueError, "duplicate listener"):
                list(checked(rows))

    def test_missing_or_reordered_trials(self):
        data = archive()
        for broken in (data[:-1], data + data[:1], data[1:] + data[:1], data[:5] + data):
            with self.assertRaises(ValueError):
                list(checked(broken))

    def test_reject_mixed_binaries_and_incomplete_preparation(self):
        for change in ("hash", "missing", "hidden", "overlap", "memory", "type"):
            rows = archive()
            prepared, direct = rows[0], rows[15]
            if change == "hash":
                direct["hashes"]["Cold.dll"] = "0" * 64
            elif change == "missing":
                prepared["prep"]["reply"] = None
            elif change == "hidden":
                direct["prep"] = prepared["prep"]
            elif change == "overlap":
                prepared["prep"]["closed"] = prepared["target"]["offer"] + 1
            elif change == "memory":
                direct["peak"] = direct["rss"] - 1
            else:
                prepared["point"][3] = False
            with self.subTest(change), self.assertRaises(ValueError):
                list(checked(rows))

    def test_unordered_and_missing_clocks(self):
        rows = archive()
        empty, one, full = [rows[i]["target"] for i in (0, 5, 10)]
        # With no replies to wait for the client can signal immediately.
        check_listener(dict(empty, sent=empty["armed"]), 0)
        # Other handlers and the Listen return can follow the front reply.
        check_listener(dict(full, last=full["sent"], returned=full["done"]), 128)
        for count, changed in (
            (0, dict(empty, reply=empty["start"])),
            (0, dict(empty, calls=False)),
            (1, dict(one, last=one["front"] + 1)),
            (1, dict(one, front=None)),
            (128, dict(full, calls=127)),
            (128, dict(full, send=full["armed"] + 1)),
            (128, dict(full, start=full["armed"] - 1)),
            (128, dict(full, reply=full["front"] - 1)),
            (128, dict(full, last=full["sent"] + 1)),
            (128, dict(full, closed=full["joined"] - 1)),
            (128, dict(full, returned=full["done"] + 1)),
        ):
            with self.subTest(count=count, changed=changed), self.assertRaises(ValueError):
                check_listener(changed, count)

    def test_decision_direction_and_noise(self):
        # The placement helper calls the two direct runs "later" when the
        # prepared listener wins. An equal gap and spread is inconclusive.
        for a, b, expected in ((90, 94, (0, 1, 0)), (110, 114, (1, 0, 0)), (110, 120, (0, 0, 1))):
            samples = [((pos, "separate", arm, 1, trial), {"reply": value})
                       for pos, (arm, value) in enumerate((("direct", a), ("prepare", 100), ("direct", b)))
                       for trial in range(5)]
            self.assertEqual(compare(samples, 1, "separate", "reply")[2], expected)
