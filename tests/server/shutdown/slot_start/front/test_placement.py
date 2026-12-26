"""Check that the client and listener clocks have a consistent ordering."""
from copy import deepcopy
import socket
from unittest import TestCase

from .placement import ORDER, POOL, REPEAT, SIGNAL, checked, compare, direction, response, sample
from .test_report import rows


class Placement(TestCase):
    def test_reply_bytes(self):
        wire = (b"HTTP/1.1 200 OK\r\nDate: Sat, 26 Dec 2026 09:15:00 GMT\r\n"
                b"Content-Length: 2\r\n\r\nok")
        self.assertGreater(self.read(wire), 0)
        for bad in (wire[:-1], wire[:-1] + b"x", wire.replace(b"Sat", b"Sun")):
            with self.assertRaises(ValueError):
                self.read(bad)

    @staticmethod
    def read(wire):
        sender, receiver = socket.socketpair()
        with sender, receiver:
            sender.sendall(wire)
            sender.shutdown(socket.SHUT_WR)
            return response(receiver)

    def test_measurements(self):
        for name, order in (("placement", ORDER), ("repeat", REPEAT)):
            data = rows(name)
            groups = list(checked(data, order))
            if name == "repeat":
                blocks = list(compare(groups))
                self.assertEqual(len(blocks), 16)
                for _, _, _, counts in blocks:
                    self.assertEqual(sum(counts.values()), 6)
            with self.assertRaises(ValueError):
                list(checked(data[:-1], order))

    def test_accept_intervals_cover_the_front_slot(self):
        data = rows("phases")
        for row, times in checked(data, REPEAT, phases=True):
            start = "publish" if row["arm"] == "async" else "setup"
            for t in times:
                elapsed = t["to_attempt"] + t["accept_time"] + t["to_session"] + t["to_handler"]
                self.assertEqual(t["front"] - t[start], elapsed)
        with self.assertRaisesRegex(ValueError, "comparison group"):
            list(checked(data, REPEAT))
        row = data[3]  # First gated full backlog.
        values = row["samples"][0]
        idx = row["columns"].index
        for event, bound, delta in (("attempt", "publish", -1), ("accepted", "attempt", -1),
                                    ("session", "accepted", -1), ("session", "front", 1)):
            with self.subTest(bound=bound), self.assertRaisesRegex(ValueError, "accept order"):
                altered = values.copy()
                altered[idx(event)] = values[idx(bound)] + delta
                sample(row["arm"], row["queued"], altered, phases=True)

    def test_signal_comparisons(self):
        data = rows("signal")
        groups = list(checked(data, SIGNAL, phases=True))
        results = list(compare(groups))
        self.assertEqual(len(results), 36)
        self.assertTrue(all(sum(counts.values()) == 6 for _, _, _, counts in results))
        # In this plan the candidate occupies the one-off position. "later"
        # always means that both *shipping* runs were slower.
        for row, times in groups:
            for t in times:
                t["front"] = 1 if row["arm"] == "signal" else 2
        for _, _, key, counts in compare(groups):
            if key == "front":
                self.assertEqual(counts, {"later": 6})
        with self.assertRaisesRegex(ValueError, "comparison group"):
            list(checked(data, REPEAT, phases=True))

    def test_pool_comparisons(self):
        data = rows("pool")
        groups = list(checked(data, POOL, phases=True))
        counts = {}
        for queued, reader, key, outcomes in compare(groups):
            self.assertEqual(sum(outcomes.values()), 6)
            if key in ("front", "reply", "last"):
                # "later" counts groups where both shipping runs were slower.
                bucket = counts.setdefault((queued, key), [0, 0, 0])
                for i, label in enumerate(("later", "earlier", "unclear")):
                    bucket[i] += outcomes[label]
        self.assertEqual(counts, {
            (1, "front"): [2, 4, 6], (1, "reply"): [0, 3, 9], (1, "last"): [2, 4, 6],
            (128, "front"): [1, 1, 10], (128, "reply"): [1, 3, 8], (128, "last"): [2, 1, 9],
        })
        with self.assertRaisesRegex(ValueError, "comparison group"):
            list(checked(data, SIGNAL, phases=True))

    def test_keep_late_readers(self):
        data = rows("placement")
        row = data[0]
        for s in row["samples"]:
            s[row["columns"].index("receive")] = s[row["columns"].index("reply")]
        list(checked(data, ORDER))

    def test_bad_clock(self):
        data = rows("placement")
        for event, value in (("armed", 1), ("offered", 1), ("receive", 10**12),
                             ("sent", 0), ("done", 10**12)):
            with self.subTest(event=event), self.assertRaisesRegex(ValueError, "clock bracket"):
                altered = deepcopy(data)
                altered[0]["samples"][0][data[0]["columns"].index(event)] = value
                list(checked(altered, ORDER))

    def test_all_handlers_precede_client_completion(self):
        data = rows("repeat")
        row = data[1]  # First full backlog.
        stamps = row["samples"][0]
        idx = row["columns"].index
        stamps[idx("last")] = stamps[idx("sent")] + 1
        with self.assertRaisesRegex(ValueError, "clock bracket"):
            list(checked(data, REPEAT))

    def test_bad_placement(self):
        data = rows("placement")
        data[0]["client"] = [2, 3]
        with self.assertRaisesRegex(ValueError, "comparison group"):
            list(checked(data, ORDER))

    def test_identical_binary_spread(self):
        for a, b in ((9, 11), (11, 9)):
            self.assertEqual(direction(6, a, b), "later")
            self.assertEqual(direction(14, a, b), "earlier")
            for control in (7, 10, 13):
                self.assertEqual(direction(control, a, b), "unclear")


class Registration(TestCase):
    def test_cost_before_publication(self):
        from .registration import samples
        groups = list(samples(rows("registration")))
        for row, times in groups:
            expected = 38032 if row["arm"] == "async" else 32912
            self.assertEqual({t["bytes"] for t in times}, {expected})
        outcomes = {}
        for q, reader, key, counts in compare(groups):
            self.assertEqual(sum(counts.values()), 6)
            if q == 128 and key in ("front", "reply", "last", "registration_ns"):
                total = outcomes.setdefault(key, [0, 0, 0])
                for i, label in enumerate(("later", "earlier", "unclear")):
                    total[i] += counts[label]
        self.assertEqual(outcomes, {
            "registration_ns": [1, 2, 9], "front": [2, 3, 7],
            "reply": [0, 4, 8], "last": [3, 5, 4],
        })

    def test_repeat_and_whole_process_cost(self):
        from .registration import process_totals, samples
        for archive, expected in (("registration", ((2, 5, 5), (3, 4, 5))),
                                  ("registration-repeat", ((4, 2, 6), (2, 2, 8)))):
            groups = list(samples(rows(archive)))
            totals = [tuple(c[k] for k in ("later", "earlier", "unclear"))
                      for q, _, _, c in process_totals(groups) if q == 128]
            self.assertEqual(totals, list(expected))
            self.assertEqual(sum(c["later"] for q, _, key, c in compare(groups)
                                 if q == 128 and key == "reply"), 0)
            for r, ts in groups:
                self.assertEqual({t["bytes"] for t in ts}, {38032 if r["arm"] == "async" else 32912})

    def test_registration_brackets(self):
        from .registration import samples
        data = rows("registration")
        for ns, size in [(0, 1), (1, -1), (1, 1 << 40), (1 << 40, 1)]:
            data[0]["registration"][0] = [ns, size]
            with self.subTest(ns=ns, size=size), self.assertRaises(ValueError):
                list(samples(data))
        data = rows("registration")
        data[0]["registration"].pop()
        with self.assertRaises(ValueError):
            list(samples(data))

    def test_sizes_without_clients(self):
        from .registration import savings
        data = rows("scale")
        self.assertEqual(savings(data), dict.fromkeys((1, 2, 3, 8, 32, 128, 512), 40))
        with self.assertRaises(ValueError):
            savings(data[:-1])
        data[3]["slots"] = 3
        with self.assertRaises(ValueError):
            savings(data)

    def test_launcher_groups(self):
        from collections import Counter
        import json
        from pathlib import Path
        from .registration import GROUPS, samples

        totals = {key: Counter() for key in ("front", "reply", "last")}
        for name in ("first", "repeat"):
            path = Path(__file__).parent / "groups" / (name + ".jsonl")
            data = list(map(json.loads, path.read_text().splitlines()))
            groups = list(samples(data, GROUPS))
            for row, times in groups:
                expected = 41728 if row["arm"] == "groups" else 41104
                self.assertEqual({t["bytes"] for t in times}, {expected})
            for queued, _, key, counts in compare(groups):
                if queued == 128 and key in totals:
                    totals[key].update(counts)
            with self.assertRaisesRegex(ValueError, "wrong comparison group"):
                list(samples(data))
        # "later" counts times when both copies of the shipping build
        # were slower than the candidate by more than their own spread.
        self.assertEqual(totals["front"], {"later": 7, "earlier": 2, "unclear": 15})
        self.assertEqual(totals["reply"], {"later": 3, "earlier": 5, "unclear": 16})
        self.assertEqual(totals["last"], {"later": 3, "earlier": 4, "unclear": 17})
