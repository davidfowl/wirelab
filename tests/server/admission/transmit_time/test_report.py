"""Synthetic one-client exchanges for the Linux TX observer."""
from copy import deepcopy
from unittest import TestCase

from .report import LIMIT, followups, interval, stats


def trace(split=False):
    # Construct final byte IDs by accumulating the actual write lengths.
    sizes = [38] + [37] * 39 + [36] if split else [37] * 41
    starts = [10 + 20 * i for i in range(41)]
    peer = dict(port=8001, sends=starts, sent=[s + 4 for s in starts[1:]],
                replies=[s + 10 for s in starts])
    # Clock intersection [100, 102]. Waiter TX can precede sendall return.
    waiter = dict(port=8002, connected=200, sent=207, received=210)
    records = []
    total = 0
    for size, start in zip(sizes, starts, strict=True):
        total += size
        records.append([total - 1, start + 105])
    return dict(split=split, start_ns=0, before=[0, 102, 2], after=[900, 1002, 902], end_ns=903,
                clients=[peer], waiter=waiter, tx={"8001": records, "8002": [[36, 305]]})


class Report(TestCase):
    def test_whole_and_split_ids(self):
        for split in (False, True):
            t = trace(split)
            rows = list(followups(t))
            self.assertEqual(len(rows), 40)
            self.assertEqual([r["number"] for r in rows], list(range(1, 41)))
            self.assertEqual(rows[0]["record"][0], 74 if split else 73)
            self.assertEqual(rows[-2]["record"][0], 1480 if split else 1479)
            self.assertEqual(rows[-1]["record"][0], 1516)
            self.assertEqual((rows[0]["verified"], rows[0]["attempt"], rows[0]["lo"],
                              rows[0]["post"], rows[0]["hi"]), (20, 30, 33, 34, 35))
            for i in (0, 1, 39, 40):
                wrong = deepcopy(t)
                wrong["tx"]["8001"][i][0] += -1 if split and i < 40 else 1
                with self.subTest(split=split, i=i), self.assertRaises(ValueError):
                    list(followups(wrong))

    def test_last_byte_may_belong_to_successor(self):
        for split, number in ((False, 1), (True, 1), (True, 40)):
            t = trace(split)
            verified = t["clients"][0]["replies"][number]
            t["tx"]["8001"][number][1] = verified + 105
            if split and number == 1:
                self.assertGreater(list(followups(t))[0]["lo"], verified)
            else:
                with self.subTest(split=split, number=number), self.assertRaises(ValueError):
                    list(followups(t))

    def test_nonfinal_split_can_cross_the_next_attempt(self):
        t = trace(True)
        t["tx"]["8001"][1][1] = 153
        first, second, *_ = followups(t)
        self.assertGreater(first["lo"], second["attempt"])
        self.assertLessEqual(first["hi"], second["lo"])

    def test_split_stamp_after_successor_reply(self):
        t = trace(True)
        t["tx"]["8001"][1][1] = t["clients"][0]["replies"][2] + 103
        with self.assertRaises(ValueError):
            list(followups(t))

    def test_late_tx_does_not_imply_long_send_sample(self):
        result = stats([dict(attempt=0, post=10, lo=LIMIT, hi=LIMIT + 1)])
        self.assertEqual(result["tx_later_than_post"], 1)
        self.assertEqual(result["long_before"], 0)
        self.assertEqual(result["crossings"], [])

    def test_schedule_domain(self):
        for split, number, ident in ((1, 1, 74), (0, 1, 73), (False, 41, 1553),
                                     (True, 41, 1553), (False, True, 73)):
            with self.subTest(split=split, number=number), self.assertRaises(ValueError):
                interval([ident, 115], (100, 102), split, number, 10, 20)

    def test_failed_last_attempt_has_no_verification(self):
        t = trace()
        t["clients"][0]["replies"].pop()
        t["tx"]["8001"][-1][1] = 999
        last = list(followups(t))[-1]
        self.assertEqual((last["lo"], last["hi"]), (897, 899))
        self.assertGreater(last["lo"], last["post"])
        self.assertEqual(stats([last])["tx_later_than_post"], 1)
        t["tx"]["8001"][-1][1] = 1003
        with self.assertRaises(ValueError):
            list(followups(t))

    def test_missing_or_duplicate_records(self):
        for port in ("8001", "8002"):
            for operation in ("missing", "extra", "duplicate", "wrong_id"):
                t = trace()
                records = t["tx"][port]
                if operation == "missing":
                    records.pop()
                elif operation == "extra":
                    records.append(records[0])
                elif operation == "duplicate":
                    t["waiter"]["port"] = 8001
                    del t["tx"]["8002"]
                else:
                    records[-1][0] = records[0][0] if port == "8001" else 37
                with self.subTest(port=port, operation=operation), self.assertRaises(ValueError):
                    list(followups(t))
        for mutate in (lambda t: t["tx"].pop("8001"), lambda t: t["tx"].update({"8003": []}),
                       lambda t: t["clients"][0]["sent"].pop()):
            t = trace()
            mutate(t)
            with self.assertRaises(ValueError):
                list(followups(t))

    def test_clock_brackets(self):
        for bracket in ([0, 10, 2], [2, 102, 0], [0, 102], [0, True, 2],
                        [-1, 102, 2], [0, 102.0, 2], [0, 102, None]):
            t = trace()
            t["before"] = bracket
            with self.subTest(bracket=bracket), self.assertRaises(ValueError):
                list(followups(t))

    def test_interval_clips_and_rejects_invalid_inputs(self):
        self.assertEqual(interval([36, 110], (100, 102), False, 0, 10, 20), (10, 10))
        self.assertEqual(interval([36, 122], (100, 102), False, 0, 10, 20), (20, 20))
        for record in ([36, 109], [36, 123], [36], [36, 116, 0], [36, -1],
                       [36, 115.0], [36, False], [36.0, 115], [-1, 115]):
            with self.subTest(record=record), self.assertRaises(ValueError):
                interval(record, (100, 102), False, 0, 10, 20)
        with self.assertRaises(ValueError):
            interval([36, 115], (102, 100), False, 0, 10, 20)

    def test_threshold_uses_conservative_endpoints(self):
        self.assertEqual(LIMIT, 100_000_000)

        def row(lo, hi, post):
            return dict(attempt=0, lo=lo, hi=hi, post=post)

        rows = [row(LIMIT, LIMIT + 1, LIMIT), row(0, 1, LIMIT + 1),
                row(0, 1, LIMIT), row(LIMIT - 1, LIMIT + 1, LIMIT - 1),
                row(12, 14, 11)]
        report = stats(rows)
        self.assertEqual(report["count"], 5)
        self.assertEqual(report["crossings"], rows[:3])
        self.assertEqual(report["long_send"], 3)
        self.assertEqual(report["long_before"], 1)
        self.assertEqual(report["long_after"], 1)
        self.assertEqual(report["tx_later_than_post"], 1)
        self.assertEqual(report["widest_ns"], 2)
        self.assertEqual(report["before"], rows[0])
        self.assertEqual(report["after"], rows[1])
