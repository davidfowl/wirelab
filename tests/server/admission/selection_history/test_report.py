"""Offline replay controls for the selected peers in both #220 captures."""
from collections import Counter
import json
from pathlib import Path
from unittest import TestCase

from tests.library.busy_timeline import MS
from . import report

HERE = Path(__file__).parent


def launches(name):
    source = (HERE / "integration-summary.jsonl" if name == "integration.jsonl"
              else HERE.parent / "client_runqueue" / name)
    summaries = source.read_text().splitlines()[1:]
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
            ("integration.jsonl", 34, 11, 1, 51),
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

    def test_waiter_cannot_reuse_live_slot(self):
        # This peer held its slot past waiter admission.
        pressure = self.row["pressure"]
        self.assertGreater(event(self.peer, "release")[0], pressure["accept_ns"])
        for e in self.peer["events"]:
            e[1] = pressure["slot"]
        self.reject(self.row, self.history)

    def test_recheck_before_attempt(self):
        row, history = next((r, h) for r, h in launches("results.jsonl")
                            if r["name"] == "3-observed-restore")
        peer = next(p for p in history["peers"] if p["index"] == 51)
        event(peer, "recheck_read")[0] = peer["client"]["sends"][12] - 1
        peer["events"].sort(key=lambda e: e[0])
        self.reject(row, history)

    def test_busy_rejection_before_read(self):
        row, history = next((r, h) for r, h in launches("results.jsonl")
                            if r["name"] == "4-observed-queue")
        peer = next(p for p in history["peers"] if p["index"] == 81)
        follow = peer["client"]["sends"][33]
        event(peer, "candidate")[0] = follow - 200
        event(peer, "reject")[0] = follow - 100
        peer["events"].sort(key=lambda e: e[0])
        self.reject(row, history)

    def test_missing_earlier_read(self):
        # Removing the initial GET read must not leave later ordinals intact.
        read = next(e for e in self.peer["events"] if e[3] == "read")
        self.peer["events"].remove(read)
        self.reject(self.row, self.history)

    def test_partial_recheck(self):
        extra = event(self.peer, "recheck_read")
        read = next(e for e in self.peer["events"] if e[3] == "read" and e[0] >= extra[0])
        extra[4] = read[4] = 1
        self.reject(self.row, self.history)

    def test_ambiguous_poll_with_no_selections(self):
        row, history = next((r, h) for r, h in launches("results.jsonl") if not h["peers"])
        history["polls"].insert(0, history["polls"][0])
        self.reject(row, history)

    def test_short_pause_requires_raw_evidence(self):
        for change in ("remove", "shift", "duplicate", "shorten", "decreasing"):
            row, history = next((r, h) for r, h in launches("integration.jsonl") if "short" in h)
            item = history["short"][0]
            if change == "remove":
                history["short"].pop(0)
            elif change == "shift":
                item[3] += 1
            elif change == "duplicate":
                history["short"].append(item)
            elif change == "shorten":
                item[5][1] -= 1  # absolute sleep deadline
            else:
                item[5][-1] = item[5][-2] - 1
            with self.subTest(change=change):
                self.reject(row, history)

    def test_contrasts(self):
        for name, expected in (("results", (2, 1, 18)), ("repeat", (2, 0, 6)),
                               ("integration", (0, 1, 4))):
            labels = Counter()
            for row, history in launches(name + ".jsonl"):
                triples, pairs = report.contrasts(report.check(row, history))
                labels.update(label for label, _ in triples)
                labels["pairs"] += len(pairs)
            self.assertEqual((labels["reply"], labels["EOF"], labels["pairs"]), expected)

    def test_distinct_polls_cannot_be_pooled(self):
        row, history = next((r, h) for r, h in launches("integration.jsonl")
                            if r["name"] == "3-observed-restore")
        launch = [(t, outcome) for t, outcome in report.check(row, history)
                  if t["index"] in (88, 125, 14)]
        triples, pairs = report.contrasts(launch)
        self.assertEqual([(label, [t["index"] for t in triple]) for label, triple in triples],
                         [("EOF", [88, 125, 14])])
        self.assertEqual([(a["index"], b["index"]) for a, b in pairs], [(88, 125)])
        next(t for t, _ in launch if t["index"] == 125)["poll"] += 1
        self.assertEqual(report.contrasts(launch), ([], []))
