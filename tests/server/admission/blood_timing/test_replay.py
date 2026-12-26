"""Alter one observed property at a time, leaving the client result intact."""
import json
from pathlib import Path
import unittest

from . import replay


HERE = Path(__file__).with_name("observations")


class Workers(unittest.TestCase):
    def setUp(self):
        self.trace = json.loads((HERE / "delayed.json").read_text())
        self.lines = (HERE / "delayed.log").read_text().splitlines()

    def check(self):
        return replay.verify("delayed", self.trace, replay.events(self.lines))

    def test_saved(self):
        replay.replay(HERE)

    def test_selected_early_then_delayed(self):
        i, = [i for i, line in enumerate(self.lines) if " selected " in line]
        _, worker, _, stamp = self.lines[i].split()
        self.lines[i] = f"{int(stamp) + 10_000_000} {worker} selected {stamp}"
        with self.assertRaisesRegex(ValueError, "selection age"):
            self.check()

    def test_invented_worker(self):
        port = self.trace["new"]
        i, = [i for i, line in enumerate(self.lines) if line.endswith(f" accept {port}")]
        previous = self.lines[i].split()[1]
        for j in range(i, len(self.lines)):
            ns, worker, name, value = self.lines[j].split()
            if worker == previous:
                self.lines[j] = f"{ns} 9 {name} {value}"
        with self.assertRaisesRegex(ValueError, "configured pool"):
            self.check()

    def test_clock_reverses_between_clients(self):
        i, = [i for i, line in enumerate(self.lines) if line.endswith(f" accept {self.trace['new']}")]
        self.lines[i] = "1 " + self.lines[i].split(" ", 1)[1]
        with self.assertRaisesRegex(ValueError, "worker time"):
            self.check()

    def test_stale_selection(self):
        i, = [i for i, line in enumerate(self.lines) if " retire " in line]
        self.lines[i] = self.lines[i].rsplit(" ", 1)[0] + " 0"
        with self.assertRaisesRegex(ValueError, "stale retirement"):
            self.check()

    def test_second_writer_released(self):
        self.trace["releases"].append(self.trace["readable"])
        with self.assertRaisesRegex(ValueError, "extra writer release"):
            self.check()
