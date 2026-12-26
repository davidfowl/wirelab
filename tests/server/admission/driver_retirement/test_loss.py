"""Synthetic EOF witnesses for the driver comparison. Times are in nanoseconds."""
from unittest import TestCase

from . import report

MS = 1_000_000


def late_eof():
    # The previous reply was verified 10 ms after the idle mark. The next
    # attempt starts after send shutdown, only 96 ms after verification.
    worker = dict(mode="busy", index=7, number=3, port=12345, slot=5,
                  send=MS, read=2 * MS, resume=3 * MS, respond=4 * MS, replied=5 * MS,
                  mark=10 * MS, stamp=10, poll=109 * MS, scan=110, candidate=110 * MS,
                  decision="retire", observed=10, decision_ns=111 * MS,
                  read_cancel=112 * MS, shutdown=113 * MS, close=114 * MS, release=115 * MS,
                  received=20 * MS, follow=116 * MS, sent=117 * MS, eof=118 * MS)
    return dict(index=7, number=3, error="EOF", failed=118 * MS, worker=worker,
                observation="after send shutdown", since_send_ns=115 * MS,
                pause_ns=96 * MS, before_verify_ns=10 * MS, after_verify_ns=90 * MS,
                ticks=100, decision_before_send=True, lower_ns=3 * MS + 1)


class Loss(TestCase):
    def test_late_eof(self):
        miss = late_eof()
        worker = report.loss(miss)
        self.assertEqual(worker, miss["worker"])
        self.assertEqual(report.order.classify(worker), "between")

    def test_short_idle_age(self):
        miss = late_eof()
        # Keep the reported tick count consistent with the altered scan.
        miss["worker"]["scan"] = 109
        miss["ticks"] = 99
        with self.assertRaises(ValueError):
            report.loss(miss)

    def test_unmatched_failure(self):
        for field, value in (("index", 8), ("number", 2), ("failed", 119 * MS),
                             ("error", "other"), ("observation", "order unresolved"),
                             ("since_send_ns", 115 * MS - 1),
                             ("pause_ns", 96 * MS + 1), ("decision_before_send", False)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.loss({**late_eof(), field: value})

    def test_wrong_wait(self):
        for field, value in (("observed", 9), ("decision", "skip"), ("mode", "idle"),
                             ("poll", 111 * MS), ("read_cancel", 110 * MS), ("sent", 119 * MS)):
            miss = late_eof()
            miss["worker"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.loss(miss)

    def test_previous_reply(self):
        # A client can verify bytes before the server records completion,
        # but never before it begins responding to this request.
        for received in (4 * MS, 4 * MS - 1):
            miss = late_eof()
            worker = miss["worker"]
            worker["received"] = received
            miss.update(report.split_wait(worker))
            if received == worker["respond"]:
                self.assertEqual(report.loss(miss), worker)
            else:
                with self.assertRaises(ValueError):
                    report.loss(miss)
