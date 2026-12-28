"""A replacement can already be waiting before another final send."""
from collections import Counter
import gzip
import json
import unittest

from . import client_process as study, test_close_paths, test_split_history as history
from .. import dispatch


def relative(first, second):
    if first["replies"][-1] < second["sends"][-1]:
        return "reconnected"
    if first["verified"][-1] < second["sends"][-1]:
        return "verified"
    return "overlap"


def observe(row):
    trace = row["trace"]
    dispatch.path(trace)  # Includes matching every announced close to a distinct new port.
    clients = sorted((c for c in trace["clients"] if c.get("announced")),
                     key=lambda c: c["sends"][-1])
    # Decide only what preceded the second attempt, even if more followed.
    if len(clients) > 1:
        return len(clients), relative(clients[0], clients[1])


class ReturnOrder(unittest.TestCase):
    def test_boundary(self):
        first = dict(verified=[10], replies=[20])
        for attempt, label in [(10, "overlap"), (11, "verified"),
                               (20, "verified"), (21, "reconnected")]:
            self.assertEqual(relative(first, dict(sends=[attempt])), label)

    def test_drivers(self):
        outcomes = {}
        for reverse in (False, True):
            name = "client-process" + ("-reverse" if reverse else "") + ".jsonl.gz"
            with gzip.open(history.HERE / name, "rt") as stream:
                for line, (n, driver) in zip(stream, study.order(reverse), strict=True):
                    row = json.loads(line)
                    study.score(row, n, driver)
                    result = observe(row)
                    if result:
                        outcomes[reverse, n, driver] = result
        self.assertEqual(outcomes, {
            (False, "2", "together"): (2, "reconnected"),
            (False, "4", "processes"): (2, "reconnected"),
            (True, "4", "together"): (2, "verified"),
        })

    def test_original_schedules(self):
        counts = Counter(observe(row) for row, traced in test_close_paths.orders() if traced)
        self.assertEqual(counts, {
            None: 116,
            (2, "reconnected"): 14, (3, "reconnected"): 1, (4, "reconnected"): 1,
            (2, "verified"): 13, (3, "verified"): 3,
            (2, "overlap"): 1, (3, "overlap"): 1,
        })
