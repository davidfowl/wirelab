"""Offline controls for the watcher join and unchanged #210 gates."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from tests.library.busy_timeline import events, MS
from ..batch_limit.test_report import capture
from . import report

HERE = Path(__file__).resolve().parent


def sample(age=499, idle=300):
    now = 1000 + age
    poll = now * MS
    mark = (now - idle) * MS
    claim = dict(poll=poll, scan=now, candidate=poll + 2, stamp=now - idle,
                 mark=mark, replied=mark - 1)
    return dict(server=dict(start_ns=100 * MS, end_ns=2000 * MS), terminal=[], retirements=1,
                pressure=dict(poll_ns=1000 * MS), survivors=[claim], misses=[],
                windows=[[1000 * MS, 1000 * MS + 1, 1000, 1000], [poll, poll + 1, 1000, now]])


class Report(TestCase):
    def test_observed_eligibility(self):
        # Rebuild the Lean inputs from raw tick fields, independently of
        # the pressure, age and floor calculated by the Python replay.
        lines = [(HERE / "Window.lean").read_text(), "open PressureWindow"]
        rows = json.loads((HERE / "busy.json").read_text())["window"]["launches"]
        self.assertEqual(sum(len(r["terminal"]) for r in rows), 8)
        for row in rows + [sample(499, 300), sample(500, 100), sample(501, 100)]:
            scans = {poll: (anchor, now) for poll, _, anchor, now in row["windows"]}
            claims = (row["survivors"] + [m["worker"] for m in row["misses"] if "worker" in m]
                      + row["terminal"])
            for claim, result in zip(claims, report.check_windows(row), strict=True):
                anchor, now = scans[claim["poll"]]
                stamp = claim["mark"] // MS
                pressure, age, floor = result
                # These claims follow a completed reply. The model does
                # not establish worker identity or completeness of the log.
                self.assertLessEqual(claim["replied"], claim["mark"])
                lines.append(f"example : ({now} : Nat) - {anchor} = {pressure} ∧ "
                             f"{now} - {stamp} = {age} ∧ floorTicks {anchor} {now} true = {floor} ∧ "
                             f"eligible {anchor} {now} {stamp} true := by unfold eligible; decide")
        with TemporaryDirectory() as folder:
            proof = Path(folder) / "Observed.lean"
            proof.write_text("\n".join(lines) + "\n")
            subprocess.run(["lean", "-DwarningAsError=true", proof], check=True, timeout=90)

    def test_log(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "server.log"
            path.write_text("busy 1000000000 -1 0 queued 0 0\n"
                            "busy 1000000001 1 12345 read 1 0\n"
                            "busy 1000000002 -1 0 window 1000 1000\n")
            poll, read, window = events(path)
        self.assertEqual(report.windows([poll, read, window]), [[1000 * MS, 1000 * MS + 2, 1000, 1000]])
        for rows in ([poll], [window], [poll, poll, window], [poll, window, window]):
            with self.assertRaises(ValueError):
                report.windows(rows)

    def test_floors(self):
        for age, required in ((499, 300), (500, 100), (501, 100)):
            for missed in (False, True):
                row = sample(age, required)
                worker = row["survivors"][0]
                if missed:
                    row["misses"].append(dict(index=1, worker=row["survivors"].pop()))
                self.assertEqual(report.check_windows(row), [(age, required, required)])
                worker["stamp"] += 1
                worker["mark"] += MS
                with self.assertRaisesRegex(ValueError, "floor"):
                    report.check_windows(row)

    def test_reset(self):
        row = sample(600, 100)
        row["windows"][1][2] = 1600
        with self.assertRaisesRegex(ValueError, "300-tick"):
            report.check_windows(row)

    def test_inconsistent_scans(self):
        for index, field, value in ((0, 2, 999), (1, 2, 1001), (1, 3, 1500), (1, 1, 1499 * MS + 3)):
            row = sample()
            row["windows"][index][field] = value
            with self.assertRaises(ValueError):
                report.check_windows(row)
        for field in ("poll", "scan"):
            row = sample()
            row["survivors"][0][field] += 1
            with self.assertRaises(ValueError):
                report.check_windows(row)
        for index in (0, 1):
            row = sample()
            row["windows"].pop(index)
            with self.assertRaises(ValueError):
                report.check_windows(row)

    def test_idle_controls(self):
        # Use prior fixture as input to the paired checks only.
        data = capture("idle")
        with self.assertRaises(ValueError):
            report.replay("idle", data)
        data["window"] = data.pop("single")
        stream = StringIO()
        with redirect_stdout(stream):
            report.replay("idle", data)
            data["stock"]["launches"][0]["kept"] -= 1
            with self.assertRaisesRegex(SystemExit, "incomplete"):
                report.replay("idle", data)
        self.assertEqual(stream.getvalue().count("window client and server costs"), 2)
        data["window"]["launches"].pop()
        with self.assertRaises(ValueError):
            report.replay("idle", data)

    def test_terminal(self):
        row = sample(age=500, idle=100)
        claim = row["survivors"].pop()
        claim.update(index=1, count=41, received=claim["poll"], decision_ns=claim["candidate"] + 1)
        row.update(terminal=[claim], retirements=1)
        self.assertEqual(report.check_windows(row), [(500, 100, 100)])
        for key, value in (("received", claim["poll"] + 1), ("count", 40),
                           ("received", 1), ("decision_ns", 2001 * MS)):
            with self.assertRaisesRegex(ValueError, "terminal"):
                report.check_windows(dict(row, terminal=[dict(claim, **{key: value})]))
        with self.assertRaisesRegex(ValueError, "terminal"):
            report.check_windows(dict(row, terminal=[claim, claim]))
        with self.assertRaisesRegex(ValueError, "accounting"):
            report.check_windows(dict(row, terminal=[]))

    def test_terminal_cannot_also_have_a_failed_request(self):
        row = sample(age=500, idle=100)
        claim = row["survivors"].pop()
        claim.update(index=1, count=41, received=claim["poll"], decision_ns=claim["candidate"] + 1)
        row.update(terminal=[claim], misses=[dict(index=1, number=40)])
        with self.assertRaisesRegex(ValueError, "terminal"):
            report.check_windows(row)

    def test_poll_cap_counts_terminal_and_matched_claims_together(self):
        row = sample(age=500, idle=100)
        worker = row["survivors"][0]
        worker["index"] = 0
        row["terminal"] = [dict(worker, index=i, count=41, received=worker["poll"],
                                decision_ns=worker["candidate"] + i) for i in range(1, 16)]
        row["retirements"] = 16
        self.assertEqual(len(report.check_windows(row)), 16)
        row["terminal"].append(dict(row["terminal"][-1], index=16))
        row["retirements"] += 1
        with self.assertRaisesRegex(ValueError, "poll budget"):
            report.check_windows(row)
