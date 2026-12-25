"""Negative controls for the admission observer. No sockets or timers needed."""
import json
from pathlib import Path
import tempfile
import unittest

from tests.library.admission_timeline import LIMIT, Event, classify, correlate, events, replay


class AdmissionTimeline(unittest.TestCase):
    # The first worker to release a slot is not the one accepting the client.
    # Its connect call returns AFTER the server sees the queue.
    client = dict(start=10, connected=13, port=9000, sent=14, received=19)
    rows = list(events("""trace 9 poll -1 0
trace 12 queued -1 0
trace 13 retire 0 8000
trace 14 release 0 8000
trace 13 retire 7 8007
trace 16 release 7 8007
trace 17 accept 7 9000
trace 18 respond 7 9000
trace 20 replied 7 9000"""))

    def test_publish_order_is_not_ownership_order(self):
        t = correlate(self.client, reversed(self.rows))
        self.assertEqual((t["slot"], t["replaced"], t["release"]), (7, 8007, 16))
        self.assertEqual(t["last_empty_poll"], 9)
        self.assertGreater(t["replied"], t["received"])

    def test_two_observations_of_the_same_queued_peer(self):
        later = Event(15, "queued", -1, 0)
        self.assertEqual(correlate(self.client, [later, *self.rows]), correlate(self.client, self.rows))

    def test_delayed_release_holds_one_batch(self):
        # 16 distinct selections, then a second scan before any release.
        rows = [r for r in self.rows if r.name != "release" or r.slot == 7]
        rows += [Event(13, "retire", n, 8000 + n) for n in range(1, 16) if n != 7]
        rows += [Event(14, "queued", -1, 0), Event(15, "second_scan", -1, 0)]
        held = correlate(self.client, reversed(rows))
        self.assertEqual((held["retired"], held["second_scan"]), (16, 15))
        for bad in [rows + [Event(15, "retire", 16, 8016)], rows + [Event(14, "release", 0, 8000)],
                    [Event(13, "retire", 128, 8001) if r.slot == 1 else r for r in rows],
                    [Event(13, "retire", 1, 0) if r.slot == 1 else r for r in rows]]:
            with self.subTest(rows=bad), self.assertRaisesRegex(ValueError, "first batch"):
                correlate(self.client, bad)

    def test_only_release_changes(self):
        held = correlate(self.client, self.rows)
        released = correlate(self.client, [Event(14, "release", 7, 8007)
                                          if r.name == "release" and r.slot == 7 else r for r in self.rows])
        self.assertEqual(classify(held, 5), "release")
        self.assertEqual(classify(released, 5), "accept")

    def test_exact_markers(self):
        t = correlate(self.client, self.rows)
        for limit, expected in enumerate(("queued", "retire", "release", "release", "release", "accept",
                                          "respond", "received", "received", "onTime"), start=1):
            with self.subTest(limit=limit):
                self.assertEqual(classify(t, limit), expected)

    def test_refuse_ambiguous_or_missing_events(self):
        for bad in [self.rows + [Event(16, "accept", 7, 8999)],
                    self.rows + [Event(18, "queued", -1, 0)],
                    self.rows + [Event(17, "accept", 5, 9000)],
                    [r for r in self.rows if r.name != "queued"],
                    [r for r in self.rows if r.name != "release" or r.slot != 7],
                    [Event(16, "release", 7, 8000) if r.name == "release" and r.slot == 7 else r
                     for r in self.rows],
                    [Event(18, "release", 7, 8007) if r.name == "release" and r.slot == 7 else r
                     for r in self.rows]]:
            with self.subTest(rows=bad), self.assertRaises(ValueError):
                correlate(self.client, bad)

    def test_replay_does_not_trust_the_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "record.json"
            recorded = correlate(self.client, self.rows)
            path.write_text(json.dumps(dict(recorded, pending="onTime", limit=LIMIT)))
            path.with_suffix(".log").write_text("".join(
                f"trace {r.ns} {r.name} {r.slot} {r.port}\n" for r in self.rows))
            self.assertEqual(replay(path), recorded)
            path.write_text(json.dumps(dict(recorded, release=15, pending="onTime", limit=LIMIT)))
            with self.assertRaisesRegex(ValueError, "summary differs"):
                replay(path)
