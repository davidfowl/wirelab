import csv
import io
import unittest

from measure import schedule
from analyze import COLUMNS, beyond_gaps, paired, read


class CheckComparison(unittest.TestCase):
    def test_medians_before_pairing(self):
        # A single expensive interval should not shift a launch median.
        group = paired(dict(candidate=[20, 22, 400], candidate2=[24], parent=[10], parent2=[14]))
        self.assertEqual(group, (-11, 2, 4))
        self.assertEqual(beyond_gaps([group, (-4, 2, 4), (11, 2, 4), (-3, 4, 2)]), 1)

    def test_schedule_and_controls(self):
        def parse(rows):
            data = io.StringIO()
            csv.writer(data).writerows([COLUMNS, *rows])
            data.seek(0)
            return read(data)

        rows = []
        for group, workload, position, build in schedule():
            for trial in range(1, 33):
                widths = [0] if workload == "isolated" else [0, 256]
                if trial % 2 == 0:
                    widths.reverse()
                for width in widths:
                    rows.append([group, workload, position, build, trial, width, 1024, 80, 1, 2] + [0] * 6)
        self.assertEqual(len(parse(rows)), 3072)
        with self.assertRaises(ValueError):
            parse(rows[:-1])
        with self.assertRaises(ValueError):
            parse(rows + rows[:1])
        mixed = next(i for i, row in enumerate(rows) if row[1] == "mixed")
        rows[mixed], rows[mixed + 1] = rows[mixed + 1], rows[mixed]
        with self.assertRaises(ValueError):
            parse(rows)
        rows[mixed], rows[mixed + 1] = rows[mixed + 1], rows[mixed]
        for row in rows[:32]:
            row[3] = rows[32][3]
        with self.assertRaises(ValueError):
            parse(rows)


if __name__ == "__main__":
    unittest.main()
