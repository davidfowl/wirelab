from copy import deepcopy
import unittest

from .report import HERE, check, controls, gates, read


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = read(HERE / "trials.jsonl.gz")

    def setUp(self):
        self.rows = deepcopy(self.archive)

    def test_complete(self):
        check(self.rows)
        controls((HERE / "controls.txt").read_text().splitlines())

    def test_wrong_field(self):
        lines = (HERE / "controls.txt").read_text().replace("project GET 200 304", "project GET 200 200")
        with self.assertRaisesRegex(ValueError, "selection"):
            controls(lines.splitlines())

    def test_missing_repeat_or_tampered_order(self):
        with self.assertRaises(ValueError):
            check(self.rows[:-1])
        self.rows[0], self.rows[1] = self.rows[1], self.rows[0]
        with self.assertRaisesRegex(ValueError, "order"):
            check(self.rows)

    def test_changed_client(self):
        self.rows[-1]["hashes"]["wide"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "binary"):
            check(self.rows)

    def test_missing_server_work(self):
        self.rows[0]["server"]["cpu_ns"] = 0
        with self.assertRaisesRegex(ValueError, "CPU"):
            check(self.rows)

    def test_missing_client_wait(self):
        self.rows[0]["client"]["wait_ns"].clear()
        with self.assertRaisesRegex(ValueError, "thread"):
            check(self.rows)

    def test_redial_bounds(self):
        self.rows[-1]["dials"] = 0
        with self.assertRaisesRegex(ValueError, "redial"):
            check(self.rows)

    def test_require_both_and_exceed_spread(self):
        self.assertTrue(gates([89, 90], [100, 109]))
        self.assertFalse(gates([89, 91], [100, 109]))
        self.assertFalse(gates([89, 90], [100, 110]))

    def test_within_bounds_cannot_infer_actual_close_reason(self):
        row = self.rows[0]
        self.assertEqual(row["mode"], "stock")
        row["dials"] += 1
        check(self.rows)
