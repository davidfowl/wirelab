"""Separate replies on the original sockets from work completed after reconnect."""
import unittest

from tests.library import busy_progress as busy
from . import retained


def client(port):
    sends = [port + n * (busy.PAUSE + 10) for n in range(41)]
    return dict(port=port, sends=sends, sent=[t + 1 for t in sends[1:]],
                verified=[t + 2 for t in sends[1:]], replies=[t + 3 for t in sends],
                sleep=[[t + 4, t + 4 + busy.PAUSE] for t in sends[1:]])


class Retained(unittest.TestCase):
    def setUp(self):
        self.waiter = dict(port=3, start=10, connected=11, sent=12, received=13)
        self.trace = dict(measure_reuse=True, split=False, clients=[client(1), client(2)],
                          waiter=self.waiter)

    def test_closing_reply_stays_on_original_socket(self):
        for n, expected in [(None, (82, 0, 2, 0)), (1, (43, 39, 1, 1)), (40, (82, 0, 2, 1))]:
            with self.subTest(close_after=n):
                if n:
                    self.trace["clients"][0].update(announced=[n], reconnected=[[n, 4]])
                row = retained.summarize(self.trace, 2)
                self.assertEqual((row["original_replies"], row["replacement_replies"],
                                  row["original_complete"], row["reconnects"]), expected)
                self.assertEqual(row["overlap"], 2)

    def test_replacement_cannot_establish_original_overlap(self):
        self.trace["clients"][0].update(announced=[1], reconnected=[[1, 4]])
        start = 2 * busy.PAUSE
        self.waiter.update(start=start, connected=start + 1, sent=start + 2, received=start + 3)
        row = retained.summarize(self.trace, 2)
        self.assertEqual((row["overlap"], row["original_overlap"]), (2, 1))

    def test_reconnect_without_announcement(self):
        self.trace["clients"][0]["reconnected"] = [[1, 4]]
        with self.assertRaises(ValueError):
            retained.summarize(self.trace, 2)

    def test_waiter_precedes_one_initial_reply(self):
        self.trace["clients"][1]["replies"][0] = 11
        self.assertEqual(retained.summarize(self.trace, 2)["overlap"], 1)

    def test_strict_second_before_rounding(self):
        for elapsed, expected in [(999_999_999, True), (1_000_000_000, False)]:
            with self.subTest(elapsed=elapsed):
                self.waiter["received"] = self.waiter["start"] + elapsed
                self.assertIs(retained.summarize(self.trace, 2)["under_second"], expected)
