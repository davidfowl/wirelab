"""The recorded run covers every case once, and the README's table follows from it."""
from collections import Counter
import csv
from pathlib import Path
import unittest

from tests.library.cve_public import CASES
from .run import KINDS

HERE = Path(__file__).parent
SERVERS = ("nginx", "Kestrel", "Go", "Node")


class Results(unittest.TestCase):
    def setUp(self):
        with open(HERE / "results.csv") as file:
            self.rows = list(csv.DictReader(file))

    def test_every_case_is_there_once(self):
        seen = Counter((row["server"], row["record"], row["case"]) for row in self.rows)
        self.assertEqual(seen, Counter((name, record, what) for name in SERVERS for record, what, _, _ in CASES))

    def test_table(self):
        seen = Counter((row["server"], row["kind"]) for row in self.rows)
        text = (HERE / "README.md").read_text()
        for name in SERVERS:
            self.assertIn(f"| {name} | " + " | ".join(str(seen[name, key]) for key in KINDS) + " |", text)


if __name__ == "__main__":
    unittest.main()
