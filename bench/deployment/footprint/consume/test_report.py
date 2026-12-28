from copy import deepcopy
from unittest import TestCase

from . import orders, report


class Endpoints(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = report.read()

    def test_rotation(self):
        self.assertEqual(len(report.check(self.rows)), 144)
        for size in orders.SIZES:
            for encoding in ("fixed", "chunked"):
                labels = [row["label"] for row in self.rows
                          if (row["size"], row["encoding"]) == (size, encoding)]
                for position in range(3):
                    self.assertCountEqual(labels[position::3], "ABS")

    def test_controls(self):
        for reason, edit in [
            ("swapped label", lambda r: r.update(label="B")),
            ("wrong API", lambda r: r.update(mode="buffered")),
            ("peak missing", lambda r: r["waves"][-1].update(peak_rss_kib=0)),
            ("hidden debit", lambda r: r["waves"][0]["heads"].update(free=0)),
        ]:
            rows = deepcopy(self.rows)
            edit(rows[2])
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                report.check(rows)

    def test_bad_observations(self):
        for index, mark, value in [(0, 1, 8 << 20), (2, 1, 7 << 20), (2, 10, 100), (2, 11, 503)]:
            rows = deepcopy(self.rows)
            rows[index]["waves"][0]["marks"][mark][2 if mark == 1 else 1] = value
            with self.subTest(index=index, mark=mark), self.assertRaises(ValueError):
                report.check(rows)
            with self.assertRaises(ValueError):
                orders.verify([rows[index]])
