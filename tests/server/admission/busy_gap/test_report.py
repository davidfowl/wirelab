"""Report boundaries and a real control. No sockets or .NET build required."""
import json
from pathlib import Path
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from tests.library.busy_timeline import Event, events

from tests.server.admission.busy_gap import control, report, run

FIXTURE = Path(__file__).parent / "fixture"


class Gap(TestCase):
    def test_selection_window_clips_at_both_ends(self):
        row = dict(mark=2_000_000, stamp=2, scan=102, candidate=102_000_000,
                   decision_ns=103_000_000, follow=132_000_000)
        for verification, before, after in ((1, 0, 100), (72, 70, 30), (129, 100, 0)):
            parts = report.split_wait(dict(row, received=verification * report.MS))
            self.assertEqual(parts["before_verify_ns"], before * report.MS)
            self.assertEqual(parts["after_verify_ns"], after * report.MS)
        # The candidate marker can precede the send even if the CAS marker does not.
        edge = report.split_wait(dict(row, received=72_000_000, follow=row["candidate"]))
        self.assertEqual(edge["lower_ns"], 69_000_001)
        self.assertFalse(edge["decision_before_send"])
        earlier = report.split_wait(dict(row, received=72_000_000, follow=row["candidate"] - 1))
        self.assertIsNone(earlier["lower_ns"])

    def test_first_client_read_after_close(self):
        row = control.check(FIXTURE / "pressure", "pressure")
        self.assertLess(row["close"], row["received"])
        parts = report.split_wait(row)
        self.assertGreaterEqual(parts["ticks"], 100)
        self.assertGreater(parts["lower_ns"], 0)
        self.assertEqual(parts["after_verify_ns"], 0)
        self.assertLessEqual(parts["lower_ns"], parts["before_verify_ns"])

    def test_ordinary_timer_cannot_count_as_negative_control(self):
        with self.assertRaisesRegex(ValueError, "did not produce an early retirement"):
            control.check(FIXTURE / "pressure", "early")

    def test_contradictory_history_cannot_prove_either_timer(self):
        for case in ("pressure", "early"):
            path = FIXTURE / case
            rows = list(events(path / "server.log"))
            retire, = (r for r in rows if r.name == "retire")
            for event in ("idle", "resume", "respond", "replied"):
                extra = Event(retire.ns + 1, retire.slot, retire.port, event, 0, 0)
                with self.subTest(case=case, event=event), patch.object(
                        control.timeline, "events", return_value=rows + [extra]):
                    with self.assertRaisesRegex(ValueError, "dispatch count|selected wait"):
                        control.check(path, case)

    def test_summary_rejects_changed_interval_or_omitted_result(self):
        path = FIXTURE.parent / "results/placements.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(len(report.saved(path)), 1)
        for change in ("omit", "reattribute", "alter"):
            data = json.loads(json.dumps(rows))
            miss = next(m for row in data for m in row["misses"] if "worker" in m)
            if change == "omit":
                data.pop()
            elif change == "reattribute":
                miss["index"] += 1
            else:
                miss["before_verify_ns"] += 1
            lines = StringIO("\n".join(map(json.dumps, data)))
            with self.subTest(change=change), patch.object(Path, "open", return_value=lines):
                with self.assertRaises(ValueError):
                    report.saved(path)

    def test_reversed_orders(self):
        runs = list(run.schedule())
        self.assertEqual(len(runs), 16)
        self.assertEqual([r[1:] for r in runs[:8]], [r[1:] for r in reversed(runs[8:])])
        self.assertEqual(len(set(runs)), len(runs))
