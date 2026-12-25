"""Negative controls for the two C# progress schedules. No real timers."""
from unittest import TestCase
from unittest.mock import patch

from tests.library import busy_progress as progress
from tests.library import idle_slots
from tests.library.busy_timeline import EarlyRetirement, Event, decision, MS


def peer(port):
    # Two follow-ups. First is immediate. The second starts 35 ms after
    # the first reply, including a 30 ms sleep with 3 ms overshoot.
    return dict(port=port, sends=[0, MS, 37 * MS], sent=[MS, 37 * MS],
                replies=[MS, 2 * MS, 38 * MS],
                sleep=[[3 * MS, 36 * MS], [38 * MS, 68 * MS]])


class Progress(TestCase):
    def setUp(self):
        self.peers = [peer(101), peer(102)]
        self.trace = dict(split=False, clients=self.peers,
                          waiter=dict(port=103, start=4, connected=6, sent=7, received=10))

    def check(self):
        with patch.multiple(progress, SLOTS=2, ROUNDS=2):
            return progress.summarize(self.trace)

    def test_pause_and_sleep_are_different(self):
        result, errors = self.check()
        self.assertEqual(errors, [])
        self.assertEqual(result["replies"], 6)
        self.assertEqual(result["pause_ms"]["100"], 35)
        self.assertEqual(result["sleep_overshoot_ms"]["100"], 3)

    def test_all_failures_survive_out_of_order_reporting(self):
        for i, client in enumerate(self.peers):
            client["failure"] = dict(index=i, number=1, failed=(5 - i) * MS, error="EOF")
            client.update(sends=[0, MS], sent=[MS], replies=[MS], sleep=[])
        self.trace["first"] = self.peers[1]["failure"]
        result, failures = self.check()
        self.assertEqual([e["index"] for e in failures], [1, 0])
        self.assertEqual((result["replies"], result["failed"], result["unattempted"]), (2, 2, 2))
        self.trace["first"] = failures[1]
        with self.assertRaises(ValueError):
            self.check()

    def test_short_sleep_cannot_make_a_faster_schedule_pass(self):
        self.peers[0]["sleep"][0][1] = 33 * MS - 1
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_prefix(self):
        self.trace["split"] = True
        for client in self.peers:
            client["prefix"] = client["sends"][:2]
        self.check()
        self.peers[0]["prefix"].pop()
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_waiter(self):
        self.trace["waiter"] = dict(error="no response")
        self.assertEqual(self.check()[0]["waiter_error"], "no response")

    def test_poll_to_accept_uses_the_first_poll(self):
        rows = [Event(i, -1, 0, "queued", 0, 0) for i in (2, 6, 5)]
        rows.append(Event(8, 1, 103, "accept", 0, 0))
        delay = progress.queue_delay(self.trace["waiter"], rows)
        self.assertEqual(delay["poll_to_accept_ms"], 3 / MS)

    def test_only_early_selection_counts_as_a_timer_failure(self):
        for age in (10, 99, 100):
            rows = [Event(0, 0, 101, "idle", 0, 0),
                    Event(age * MS, 0, 101, "candidate", 0, age),
                    Event(age * MS, 0, 101, "retire", 0, 0)]
            if age < 100:
                with self.assertRaises(EarlyRetirement):
                    decision(rows, [MS])
            else:
                decision(rows, [MS])
            with self.assertRaises(ValueError) as error:
                decision(rows[:-1], [MS])
            self.assertNotIsInstance(error.exception, EarlyRetirement)

    def test_ordinary_and_split_keep_the_same_bytes_and_response_count(self):
        for split in (False, True):
            writes = []

            class Client:
                def __init__(self, port):
                    pass

                def get(self, data):
                    writes.append(data)

                def close(self):
                    pass

            with patch.object(idle_slots, "Client", Client), patch.object(idle_slots, "admitted"), \
                 patch.object(idle_slots.time, "sleep"):
                idle_slots.busy(0, 1, split=split)
            self.assertEqual(len(writes), 41)
            self.assertEqual(b"".join(writes), idle_slots.GET * 41)
            self.assertEqual(writes[0], idle_slots.GET + (b"G" if split else b""))
            self.assertEqual(writes[-1], idle_slots.GET[1:] if split else idle_slots.GET)

    def test_worker_snapshot_must_cover_the_clients(self):
        self.trace.update(start_ns=0, end_ns=68 * MS,
                          metrics=dict(workers_start_ns=0, start_ns=0, end_ns=69 * MS,
                                       workers_end_ns=69 * MS, cpu_ns=100, allocated_bytes=20, rss_bytes=40))
        progress.check_window(self.trace)
        for key, time in (("start_ns", 1), ("end_ns", 68 * MS - 1)):
            with self.assertRaises(ValueError):
                progress.check_window(dict(self.trace, **{key: time}))

    def test_early_control_also_requires_late_send(self):
        trace = dict(mode="late", clients=[dict(port=101, sends=[1, 20], replies=[2])],
                     first=dict(failed=21, error="AssertionError(b'')"), waiter=dict(port=102))
        names = ("candidate", "retire", "read_cancel", "shutdown", "close", "release")
        rows = [Event(i, 0, 101, name, 0, 0) for i, name in enumerate(names, start=10)]
        rows.append(Event(16, 0, 102, "accept", 0, 0))
        progress.late_order(trace, rows)
        trace["first"]["failed"] = 0
        with self.assertRaises(ValueError):
            progress.late_order(trace, rows)
        trace["first"]["failed"] = 21
        trace["clients"][0]["sends"][1] = 13
        with self.assertRaises(ValueError):
            progress.late_order(trace, rows)

    def test_scan_is_known_only_to_the_whole_millisecond(self):
        record = dict(follow=MS, poll=9 * MS, scan=10, candidate=12 * MS, decision_ns=13 * MS,
                      shutdown=14 * MS, close=15 * MS)
        for sent, label in [(10 * MS - 1, "send returned before scan"),
                            (10 * MS, "send returned before candidate log"),
                            (12 * MS, "order unresolved")]:
            self.assertEqual(progress.order(dict(record, sent=sent)), label)

    def test_poll_refines_the_scan_bound(self):
        event = dict(follow=MS, scan=10, poll=10 * MS + 2, sent=10 * MS + 1,
                     candidate=12 * MS, decision_ns=13 * MS, shutdown=14 * MS, close=15 * MS)
        self.assertEqual(progress.order(event), "send returned before scan")
        self.assertEqual(progress.order(dict(event, sent=event["poll"])), "send returned before candidate log")
