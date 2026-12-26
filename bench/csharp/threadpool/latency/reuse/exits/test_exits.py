import csv
from pathlib import Path
import unittest

from .report import validate
from .run import PAYLOAD, WINDOW_MS


def rows(name="progress"):
    with Path(__file__).with_name(name + ".csv").open() as source:
        return list(csv.DictReader(source))


class ExitTests(unittest.TestCase):
    def test_schedules(self):
        for name in ("trials", "progress", "drain"):
            data = rows(name)
            validate(data, drain=name == "drain")
            for bad in (data[:-1], data[::-1], data + data[:1]):
                with self.assertRaises(ValueError):
                    validate(bad, drain=name == "drain")

    def test_distinguish_a_stalled_control_from_a_late_sender(self):
        data = rows()
        index = next(i for i, row in enumerate(data)
                     if (row["build"], row["cause"], row["wait"]) == ("success", "close", "sync"))
        for change in (dict(send_us=WINDOW_MS * 1000), dict(held_us=1), dict(window_ms=3000),
                       dict(complete=8, pending=0, pool=1), dict(complete=1, pending=7)):
            bad = data.copy()
            bad[index] = dict(data[index], **change)
            with self.assertRaises(ValueError):
                validate(bad)

    def test_failure_is_terminal(self):
        data = rows("drain")
        for change in (dict(completed=2), dict(outcome="Cancelled"), dict(error="IOException"),
                       dict(prefix=len(PAYLOAD)), dict(pool=0)):
            bad = data.copy()
            bad[-1] = dict(data[-1], **change)
            with self.assertRaises(ValueError):
                validate(bad, drain=True)

    def test_possible_cancelled_loop_trace_is_not_required(self):
        # The model permits this trace but the captured cancellation
        # consistently resumed on a worker. Distinguish policy from site.
        data = rows()
        index = next(i for i, row in enumerate(data)
                     if (row["build"], row["cause"], row["wait"]) == ("success", "cancel", "sync"))
        data[index].update(pool=0, complete=0, pending=8)
        validate(data)
        data[-1].update(pool=0, complete=0, pending=8)
        with self.assertRaises(ValueError):
            validate(data)
