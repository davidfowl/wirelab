import unittest

from . import replay


class Window(unittest.TestCase):
    def setUp(self):
        self.rows = replay.read("first")
        self.case = self.rows[-1]

    def test_captures(self):
        replay.check(self.rows)
        replay.check(replay.read("reverse"), True)
        replay.check_eof(replay.read("eof"), self.rows)
        replay.check_guards((replay.HERE / "guards.log").read_text().splitlines())

    def test_eof_on_another_worker(self):
        rows = replay.read("eof")
        # The worker at the second boundary may have missed the first one.
        cold = rows[-1]["cuts"][0]
        cold[20:22] = [0, 0]
        replay.check_eof(rows, self.rows)
        cold[21] = 8192
        with self.assertRaisesRegex(ValueError, "window size"):
            replay.check_eof(rows, self.rows)

    def test_positive_reads(self):
        # Resurrect the actual two reads of the one-byte build. The
        # previous read offset and cursor also differ at that cut.
        previous = self.rows[5]["cuts"][-1]
        self.assertEqual(previous[5], 2)
        self.case["cuts"][-1][5] = previous[5]
        with self.assertRaisesRegex(ValueError, "positive"):
            replay.check(self.rows)

    def test_hidden_cold_allocation(self):
        full = next(r for r in self.rows if r["arm"] == "window" and
                    r["cuts"][1][21] > r["cuts"][1][20])["cuts"][1]
        full[16:20] = [0, 0, 0, 0]
        with self.assertRaisesRegex(ValueError, "allocation"):
            replay.check(self.rows)

    def test_missing_copy(self):
        self.case["cuts"][-1][-1] -= 1
        with self.assertRaisesRegex(ValueError, "staged"):
            replay.check(self.rows)

    def test_growth_at_empty_read(self):
        self.case["cuts"][1][10] *= 2
        with self.assertRaisesRegex(ValueError, "handoff"):
            replay.check(self.rows)

    def test_worker_bound(self):
        self.case["cuts"][1][21] = 16384
        with self.assertRaisesRegex(ValueError, "window size"):
            replay.check(self.rows)

    def test_time_and_identity(self):
        data = replay.timing.archive(replay.HERE)
        replay.check_times(data)
        data["shared"][0]["periods"][0][1] = 10**9
        with self.assertRaisesRegex(ValueError, "probe"):
            replay.check_times(data)
