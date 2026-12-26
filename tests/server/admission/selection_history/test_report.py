"""Offline replay controls for the selected peers in both #220 captures."""
from collections import Counter
import json
from pathlib import Path
from unittest import TestCase

from tests.library.busy_timeline import MS
from . import report

HERE = Path(__file__).parent


def launches(name):
    summaries = (HERE.parent / "client_runqueue" / name).read_text().splitlines()[1:]
    histories = (HERE / name).read_text().splitlines()
    for row, history in zip(summaries, histories, strict=True):
        yield json.loads(row), json.loads(history)


def event(peer, name):
    marker, = (e for e in peer["events"] if e[3] == name)
    return marker


class SelectionHistory(TestCase):
    def test_saved(self):
        for name, lost, rechecked, original, rejected in (
            ("results.jsonl", 18, 16, 1, 1),
            ("repeat.jsonl", 8, 36, 0, 13),
        ):
            with self.subTest(name=name):
                rows = list(launches(name))
                self.assertEqual(len(rows), 16)
                counts = Counter(outcome for row, history in rows
                                 for _, outcome in report.check(row, history))
                self.assertEqual(counts, Counter({
                    "lost": lost,
                    "verified after recheck": rechecked,
                    "verified on original read": original,
                    "verified after rejection": rejected,
                }))

    def setUp(self):
        self.row, self.history = next(launches("results.jsonl"))
        self.peer, = self.history["peers"]

    def reject(self, row, history):
        with self.assertRaises(ValueError):
            report.check(row, history)

    def test_missing_peer(self):
        self.history["peers"].clear()
        self.reject(self.row, self.history)

    def test_missing_failed_history(self):
        row, history = next((r, h) for r, h in launches("repeat.jsonl")
                            if r["failed"] == len(h["peers"]) == 1)
        # Consistent local counts still omit a loss in the original summary.
        history["peers"].clear()
        history["counts"].update(candidate=0, retire=0)
        self.reject(row, history)

    def test_duplicate_index(self):
        row, history = next((r, h) for r, h in launches("repeat.jsonl") if len(h["peers"]) > 1)
        a, b = [p for p in history["peers"] if "failure" not in p["client"]][:2]
        b["index"] = a["index"]
        self.reject(row, history)

    def test_failed_peer_identity(self):
        row, history = next((r, h) for r, h in launches("results.jsonl") if r["failed"])
        peer, = history["peers"]
        peer["client"]["failure"]["index"] += 1
        self.reject(row, history)

    def test_early_scan(self):
        candidate = event(self.peer, "candidate")
        polls = self.history["polls"]
        # Keep the preceding poll and scan in the same tick. The later
        # candidate marker does not increase age at the scan.
        i = max(i for i, poll in enumerate(polls) if poll < candidate[0])
        candidate[5] = candidate[4] + 99
        polls[i] = candidate[5] * MS
        self.assertLess(polls[i - 1], polls[i])
        self.reject(self.row, self.history)

    def test_wrong_recheck_bytes(self):
        event(self.peer, "recheck_read")[4] -= 1
        self.reject(self.row, self.history)

    def test_missing_cancellation(self):
        self.peer["events"].remove(event(self.peer, "cancelled"))
        self.reject(self.row, self.history)

    def test_wrong_stamp(self):
        event(self.peer, "retire")[5] += 1
        self.reject(self.row, self.history)

    def test_wrong_launch(self):
        self.history["name"] = "1-observed-queue"
        self.reject(self.row, self.history)

    def test_wrong_waiter(self):
        self.history["waiter"]["received"] += MS
        self.reject(self.row, self.history)

    def test_missing_response(self):
        self.peer["client"]["replies"].pop()
        self.reject(self.row, self.history)

    def test_waiter_is_not_an_incumbent(self):
        self.history["waiter"]["port"] = self.peer["client"]["port"]
        self.reject(self.row, self.history)

    def test_missing_pressure_poll(self):
        self.history["polls"].remove(self.row["pressure"]["poll_ns"])
        self.reject(self.row, self.history)

    def test_shifted_attempt(self):
        client = self.peer["client"]
        candidate = event(self.peer, "candidate")[0]
        client["sends"][30] = candidate + 100
        client["sent"][29] = candidate + 200
        with self.assertRaisesRegex(ValueError, "retained client"):
            report.check(self.row, self.history)

    def test_missing_recheck(self):
        self.peer["events"].remove(event(self.peer, "recheck_read"))
        self.reject(self.row, self.history)
