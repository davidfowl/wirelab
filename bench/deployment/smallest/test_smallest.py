"""The recorded series is complete, and the client still fits bench/scale/main.go."""
from collections import Counter
import csv
from pathlib import Path
import unittest

from .client import source
from .collect import CONNECTIONS
from .run import CASES, CSHARP, OTHERS

HERE = Path(__file__).parent


def rows(name):
    with open(HERE / name) as file:
        return list(csv.DictReader(file))


class Smallest(unittest.TestCase):
    def test_client(self):
        text = source()
        self.assertLess(text.index("dials.Load())\n"), text.index("ReadByte()"))
        self.assertLess(text.index("ReadByte()"), text.index("runtime.KeepAlive(idle)"))

    def test_every_start_is_there_once(self):
        seen = Counter((row["round"], row["case"], row["server"]) for row in rows("trials.csv"))
        self.assertEqual(seen, Counter((str(turn), case, name) for turn in range(1, 6) for case in CASES for name in [*CSHARP, *OTHERS]))

    def test_connections_were_open_when_collected(self):
        for name in ("collect.csv", "collect-server.csv"):
            open_rows = [row for row in rows(name) if "GETs" in row["step"] or row["step"] == "collected"]
            self.assertEqual(len(open_rows), 20)
            for row in open_rows:
                self.assertGreaterEqual(int(row["sockets"]), CONNECTIONS)


if __name__ == "__main__":
    unittest.main()
