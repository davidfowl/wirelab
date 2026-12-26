"""Check the compact record and challenge the byte-ID and clock joins."""
import json
from pathlib import Path
import unittest

from . import report

HERE = Path(__file__).parent


def load(name):
    return json.loads((HERE / (name + ".json")).read_text())


class Replay(unittest.TestCase):
    def setUp(self):
        self.data = load("repeat")
        self.rows = self.data["runs"]
        self.loss = self.rows[5]["losses"][0]

    def reject(self):
        with self.assertRaises(ValueError):
            report.validate(self.data)

    def test_capture(self):
        for name, counts, expected in (("first", (1, 2), "before_attempt"),
                                       ("repeat", (3, 6), "before_attempt"),
                                       ("controls", (1, 1), "between")):
            workers, stamps = report.validate(load(name))
            self.assertEqual((len(workers), len(stamps)), counts)
            self.assertEqual({report.order.classify(*s) for s in workers}, {expected})

    def test_ordinary_lean_inputs(self):
        m, = self.rows[11]["losses"]
        self.assertIsNone(m["worker"])
        self.assertEqual(m["attempt"] - m["previous"], 68078382)
        self.assertEqual(m["window"]["lo"] - m["previous"], 128967444)

    def test_wrong_build(self):
        self.rows[11]["losses"][0]["worker"] = self.loss["worker"]
        self.reject()

    def test_missing_row(self):
        self.rows.pop()
        self.reject()

    def test_wrong_cpu(self):
        self.rows[0]["server_cpu"] = self.rows[0]["client_cpu"]
        self.reject()

    def test_early_selection(self):
        w = self.loss["worker"]
        w["selected"] = w["idle"] + 99999999
        self.reject()

    def test_bad_byte_id(self):
        self.loss["window"]["record"][0] += 1
        self.reject()

    def test_changed_tx_bound(self):
        self.loss["window"]["lo"] -= 1
        self.reject()

    def test_wrong_total(self):
        self.rows[5]["unattempted"] += 1
        self.reject()

    def test_ends_before_eof(self):
        t = self.loss["worker"]
        t["retired"] = t["leave"] = self.loss["failed"] + 1
        self.reject()

    def test_eof_without_send_completion(self):
        self.loss["post"] = None
        self.reject()

    def test_empty_receive_is_not_a_new_input(self):
        self.rows[5]["starts"] += 1
        self.rows[5]["earlier_tx"] += 1
        self.reject()

    def test_retirement_order_count(self):
        self.rows[5]["retired_before_attempt"] = 0
        self.reject()

    def test_missing_stamp_despite_complete_ids(self):
        self.rows[5]["earlier_tx"] -= 1
        self.rows[5]["missing_input_tx"] += 1
        self.reject()

    def test_wrong_waiter_duration(self):
        self.rows[5]["waiter_enter_ms"] += 1
        self.reject()

    def test_nonfinite_metric(self):
        self.rows[5]["client_ms"] = float("inf")
        self.reject()

    def test_short_hold(self):
        self.rows[16]["losses"][0]["delay"][1] -= 100000000
        self.reject()

    def test_gaps_preserve_byte_ids(self):
        peer = dict(sends=[10, 30, 50], replies=[20, 40, 60])
        for split in (False, True):
            records = [[110 + split, 55], [36 + split, 15]]
            matched = report.packets(peer, records, split, (0, 0), 80)
            self.assertEqual(set(matched), {0, 2})
            self.assertEqual(matched[2]["lo"], 55)
            with self.assertRaises(ValueError):
                report.packets(peer, records * 2, split, (0, 0), 80)
