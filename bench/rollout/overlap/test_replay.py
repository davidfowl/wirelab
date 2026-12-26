from copy import deepcopy
from unittest import TestCase

from .build import HERE
from .replay import check, read, validate
from .run import MODES


class Handover(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds, cls.exit = read(HERE / "exit.jsonl")
        cls.again, cls.drain = read(HERE / "drain.jsonl")

    def test_archives(self):
        self.assertEqual(self.builds, self.again)
        for rows, after_drain in ((self.exit, False), (self.drain, True)):
            results = check(rows, after_drain)
            self.assertEqual(len(results), 78)
            self.assertEqual(sum(len(row["requests"]) for row in rows), 4992)
            self.assertEqual(sum(request[-1] is None for row in rows for request in row["requests"]), 2)
            # A measured result, not a threshold for subsequent builds.
            matched = {(d, q, b, arm): m for (d, arm, q, b), m in results if arm in MODES}
            for key in ("wait", "last"):
                self.assertEqual(sum(m[key] < matched[d, q, b, "staged"][key]
                                     for (d, q, b, arm), m in matched.items() if arm == "warm"), 24)
            with self.assertRaises(ValueError):
                check(rows, not after_drain)

    def test_no_relabel_or_omit(self):
        with self.assertRaises(ValueError):
            check(self.exit[:-1], False)
        copied = list(self.exit)
        copied[-1] = dict(copied[-1], requests=copied[-1]["requests"][:-1])
        with self.assertRaises(ValueError):
            check(copied, False)
        # Give a legitimate earlier trial the correct place in the order.
        row = next(r for r in self.exit if r["point"][:3] == copied[-1]["point"][:3])
        copied[-1] = dict(row, point=copied[-1]["point"])
        with self.assertRaisesRegex(ValueError, "duplicate measurement"):
            check(copied, False)

    def test_request_identity_and_order(self):
        for name in ("owner", "missing", "duplicate", "before permission", "before grant",
                     "before offer", "wrong schedule", "release", "early drain", "rss"):
            r = deepcopy(self.exit[0])
            calls, t = r["requests"], r["times"]
            if name == "owner":
                calls[2][-1], calls[5][-1] = calls[5][-1], calls[2][-1]
            elif name == "missing":
                calls[5][3] = None
            elif name == "duplicate":
                calls.append(calls[5])
            elif name == "before permission":
                calls[5][3] = t["permit"] - 1
            elif name == "before grant":
                t["grant"] = calls[2][2] - 1
            elif name == "before offer":
                calls[5][2] = t["queue"] - 1
            elif name == "wrong schedule":
                calls[5][1] -= 1
            elif name == "release":
                t["release"] = calls[5][4] - 1
            elif name == "early drain":
                t["stop"] = t["warm"] - 1
            else:
                r["rss"][1] = None
            with self.subTest(name), self.assertRaises(ValueError):
                validate(r, False)

    def test_held_upload_cannot_disappear(self):
        for column in (3, 4, 5):
            r = deepcopy(self.exit[1])
            r["requests"][2][column] = self.exit[0]["requests"][2][column]
            with self.assertRaisesRegex(ValueError, "expired upload"):
                validate(r, False)
        r = deepcopy(self.exit[1])
        r["times"]["eof"] = r["times"]["stop"] + 4_995_999_999
        with self.assertRaisesRegex(ValueError, "early EOF"):
            validate(r, False)

    def test_veto_leaves_old_generation_in_charge(self):
        r = deepcopy(self.exit[2])
        r["requests"][5][-1] = "n"
        with self.assertRaisesRegex(ValueError, "wrong generation"):
            validate(r, False)

    def test_rejection_can_dispatch_before_stop_but_reply_read_follows_ack(self):
        for rows in (self.exit, self.drain):
            r = deepcopy(rows[2])
            t = r["times"]
            r["requests"][2][3] = t["release"] + 1
            validate(r, False)
            r["requests"][2][4] = t["cancelled"] - 1
            with self.assertRaises(ValueError):
                validate(r, False)
