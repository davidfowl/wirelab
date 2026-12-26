"""Offline controls. The #210 fixture supplies synthetic inputs for this policy."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from ..batch_limit.test_report import capture
from . import report


class Report(TestCase):
    def setUp(self):
        self.data = capture("idle")
        self.data["short"] = self.data.pop("single")
        self.row = self.data["short"]["launches"][1]
        for arm in self.data.values():
            for row in arm["launches"]:
                for waiter in row["waiters"]:
                    waiter["replied"] = waiter["respond"]
        self.output = StringIO()

    def replay(self):
        with redirect_stdout(self.output):
            report.replay("idle", self.data)

    def insert_poll(self, when):
        self.row["poll_ns"].insert(1, when)
        self.row["polls"] += 1

    def test_jitter_and_empty_scan(self):
        polls = self.row["poll_ns"]
        self.insert_poll(polls[0] + 9_900_000)
        self.replay()
        self.assertEqual(report.gaps(self.row)[:2],
                         [(9_900_000, True), (polls[2] - polls[1], False)])
        self.assertIn("short 1-idle-16", self.output.getvalue())

    def test_missing_claim_unknown(self):
        row = self.row
        row["claims"] = [c for c in row["claims"] if c["poll"] != row["poll_ns"][0]]
        from ..batch_limit.idle import missing
        row["missing"] = missing(row)
        with self.assertRaisesRegex(SystemExit, "incomplete"):
            self.replay()
        self.assertIsNone(report.gaps(row)[0][1])
        self.assertIn("short 1-idle-16", self.output.getvalue())

    def test_duplicate_poll(self):
        self.row["poll_ns"].insert(1, self.row["poll_ns"][0])
        with self.assertRaisesRegex(ValueError, "duplicate poll"):
            self.replay()

    def test_interleaved_decision(self):
        first = min(self.row["claims"], key=lambda c: c["poll"])
        self.insert_poll(first["decision_ns"] - 1)
        with self.assertRaisesRegex(ValueError, "previous decision"):
            self.replay()

    def test_two_claims_on_one_poll(self):
        polls = self.row["poll_ns"]
        removed = polls.pop(1)
        self.row["polls"] -= 1
        next(c for c in self.row["claims"] if c["poll"] == removed)["poll"] = polls[0]
        with self.assertRaisesRegex(ValueError, "budget"):
            self.replay()

    def test_floor(self):
        claim = self.row["claims"][0]
        for age in (100, 99):
            claim["stamp"] = claim["observed"] = claim["scan"] - age
            claim["mark"] = claim["stamp"] * report.batch.MS
            if age == 100:
                self.replay()
            else:
                with self.assertRaisesRegex(ValueError, "early retirement"):
                    self.replay()

    def test_wrong_arm(self):
        self.data["single"] = self.data.pop("short")
        with self.assertRaises(ValueError):
            self.replay()

    def test_completion(self):
        waiter = self.row["waiters"][0]
        waiter["replied"] = waiter["received"] + 1
        self.replay()
        for bad in (None, waiter["respond"] - 1, self.row["end_ns"] + 1):
            waiter["replied"] = bad
            with self.assertRaisesRegex(ValueError, "completion"):
                self.replay()


class Capture(TestCase):
    """Check the saved measurements without setting targets for new runs."""

    def test_idle_results(self):
        import json
        from pathlib import Path
        from statistics import median
        from ..first_claim.test_run import checkpoints

        data = json.loads(Path(__file__).with_name("idle.json").read_text())
        with redirect_stdout(StringIO()), self.assertRaisesRegex(SystemExit, "incomplete"):
            report.replay("idle", data)
        late = [(arm, row["name"], stages) for arm, info in data.items()
                for row in info["launches"] for stages in report.late_stages(row)]
        self.assertEqual(late, [("stock", "4-idle-1", [83.455, 390.214, 1055.666, 1061.623])])
        gaps = []
        for row in data["short"]["launches"]:
            expected = [(i, i, i) for i in range(1, row["count"] + 1)]
            self.assertEqual(list(checkpoints(row)), expected)
            gaps.extend(ns for ns, success in report.gaps(row) if success)
        self.assertEqual((len(gaps), min(gaps), median(gaps), max(gaps)),
                         (60, 10448879, 12594038, 32199434))

    def test_terminal_claim(self):
        import json
        from pathlib import Path
        from . import terminal

        here = Path(__file__).parent
        data = json.loads((here / "busy.json").read_text())
        item, = json.loads((here / "terminal.json").read_text())
        self.assertEqual((item["arm"], item["launch"], item["index"]), ("short", "4-active-threads", 2))
        self.assertEqual(terminal.check(data, item), 331)
        with self.assertRaises(ValueError):
            terminal.check(data, dict(item, replies=item["replies"][:1] * 41))
        for name in ("respond", "cancelled", "close"):
            with self.assertRaises(ValueError):
                terminal.check(data, dict(item, events=[e for e in item["events"] if e[3] != name]))
        item["replies"].pop()
        with self.assertRaisesRegex(ValueError, "final reply"):
            terminal.check(data, item)

    def test_terminal_provenance(self):
        import json
        from pathlib import Path
        from . import terminal

        here = Path(__file__).parent
        data = json.loads((here / "busy.json").read_text())
        item, = json.loads((here / "terminal.json").read_text())
        row, = [r for r in data[item["arm"]]["launches"] if r["name"] == item["launch"]]

        def change(name, field, value):
            events = [e.copy() for e in item["events"]]
            next(e for e in events if e[3] == name)[field] = value
            return dict(item, events=events)

        polls = item["polls"]
        for bad in (change("respond", 2, item["port"] + 1),
                    change("read", 4, -1),
                    change("accept", 0, row["server"]["start_ns"] - 1),
                    change("cancelled", 0, row["server"]["end_ns"] + 1),
                    dict(item, polls=polls + polls[-1:]),
                    dict(item, polls=polls[::-1]),
                    dict(item, polls=[row["server"]["start_ns"] - 1] + polls),
                    dict(item, events=[e for e in item["events"] if e[3] != "resume"])):
            with self.subTest(), self.assertRaises(ValueError):
                terminal.check(data, bad)

    def test_integration(self):
        import json
        from pathlib import Path
        from ..batch_limit import idle
        from . import loop_loss

        here = Path(__file__).parent
        data = json.loads((here / "integration-idle.json").read_text())
        with redirect_stdout(StringIO()):
            report.replay("idle", data)
        for arm, displaced in (("stock", 16), ("short", 1)):
            for row in data[arm]["launches"]:
                self.assertFalse(idle.failed(row))
                self.assertEqual(row["displaced"], max(row["count"], displaced))

        data = json.loads((here / "integration-busy.json").read_text())
        for arm, totals in (("stock", (83968, 0, 0, 0)), ("short", (83941, 1, 26, 1))):
            report.batch.check_busy(data[arm], arm == "short")
            rows = data[arm]["launches"]
            self.assertEqual(tuple(sum(r[k] for r in rows) for k in
                                   ("replies", "failed", "unattempted", "retirements")), totals)
        item, = json.loads((here / "integration-loss.json").read_text())
        worker = loop_loss.check(data, item)
        self.assertEqual(worker["ticks"], 107)
        self.assertEqual(worker["follow"] - worker["shutdown"], 409565)

    def test_loop_evidence(self):
        import json
        from pathlib import Path
        from . import loop_loss

        here = Path(__file__).parent
        data = json.loads((here / "integration-busy.json").read_text())
        item, = json.loads((here / "integration-loss.json").read_text())
        peer = item["client"]
        for error in ("IncompleteReadError('1 bytes read on a total of undefined expected bytes')",
                      "IncompleteReadError('0 bytes read on a total of 10 expected bytes')",
                      "TimeoutError()"):
            bad = dict(peer, failure=dict(peer["failure"], error=error))
            with self.subTest(error=error), self.assertRaises(ValueError):
                loop_loss.check(data, dict(item, client=bad))
        for bad in (dict(item, polls=item["polls"][1:]),
                    dict(item, events=[e for e in item["events"] if e[3] != "cancelled"]),
                    dict(item, client=dict(peer, port=peer["port"] + 1)),
                    dict(item, client=dict(peer, sent=peer["sent"][:-1])),
                    dict(item, client=dict(peer, sleep=peer["sleep"][::-1]))):
            with self.subTest(), self.assertRaises(ValueError):
                loop_loss.check(data, bad)
