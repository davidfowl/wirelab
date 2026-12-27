"""Require the actual write, scheduled CPU, compiler overlap and FIFO order."""
from itertools import product
import subprocess
import unittest

from . import observer
from .capture import LIMIT, colocated, schedule
from ..replay import MISMATCH
from ..runtime_async import replay
from .replay import HERE, brackets, report, series, verify_order


class Pressure(unittest.TestCase):
    def test_cannot_replace_failed_offset_with_later_control(self):
        from .share import control
        offsets = report.records(HERE / "share/offset.jsonl")
        pin = offsets[0]["binaries"]
        self.assertEqual(control.verify(offsets, pin), [("offset", 1, "expected late, got order 3")])
        offsets[0] = offsets[3]
        with self.assertRaisesRegex(ValueError, "schedule or placement"):
            control.verify(offsets, pin)

    def test_placement_balance(self):
        expected = sorted((client, server, traced) for client, server in [(0, 0), (0, 1), (1, 0)]
                          for traced in (False, True))
        for reverse in (False, True):
            for stage in ("before", "during", "after"):
                rows = [row[1:] for row in schedule(reverse) if row[0] == stage]
                self.assertEqual(sorted(rows), expected)

    def test_reject_wrong_mask(self):
        data = report.records(HERE / "one.jsonl")
        data[0]["masks"]["server"] = [data[0]["cpus"][1]]
        with self.assertRaisesRegex(ValueError, "placement"):
            series(data, False)

    def test_reject_wrong_direction(self):
        data = report.records(HERE / "two.jsonl")
        with self.assertRaisesRegex(ValueError, "direction"):
            series(data, False)

    def test_missed_tick_is_a_miss(self):
        data = report.records(HERE / "one.jsonl")
        read = data[6]["portable"]["2"]
        read["after"]["blood"] = read["before"]["blood"]
        self.assertIn((7, "no blood tick for 2"), series(data, False))

    def test_reject_reversed_prints(self):
        row = report.records(HERE / "controls.jsonl")[0]
        # Both calls are individually plausible but 3 cannot precede 1.
        self.assertEqual(row["lines"][1][0], "interrupted 3")
        row["writers"][0].update(printing=1, printed=2)
        with self.assertRaisesRegex(ValueError, "FIFO"):
            list(brackets(row))

    def test_opposite_outcomes(self):
        rows = report.records(HERE / "controls.jsonl")
        self.assertEqual([r["reports"]["2"]["line"] for r in rows], ["interrupted 3"] * 2)
        self.assertEqual([r["decision"]["passed"] for r in rows], [0, 1])
        self.assertEqual(verify_order(rows)[0], 6)

    def test_order_against_publication_points(self):
        args, expected = [], []
        for a, b, c, d in product(range(4), repeat=4):
            orders = [x <= y for x in range(a, b + 1) for y in range(c, d + 1)]
            if any(orders):
                args.append(f"{a},{b},{c},{d}")
                # Equal clock readings permit either FIFO order.
                reverse = any(y <= x for x in range(a, b + 1) for y in range(c, d + 1))
                expected.append("ambiguous" if reverse else "forced")
        command = ["lean", "-DwarningAsError=true", "--run", HERE / "First.lean"]
        self.assertEqual(subprocess.check_output(command + args, text=True).splitlines(), expected)
        for broken in ("7,8,3,4", "2,1,3,4", "1,2,4,3"):
            result = subprocess.run(command + [broken], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("inconsistent FIFO", result.stderr + result.stdout)


def projected(control):
    # No new timings or outcomes. Hide the diagnostic task and writer clocks.
    row = {k: control[k] for k in ("begin", "end", "cpus", "masks", "before", "after",
                                   "sampled", "points", "portable", "client", "reports", "observation")}
    return dict(row, traced=False, verdict=dict(control["verdict"], type="WriterMismatch"))


class FirstReport(unittest.TestCase):
    def setUp(self):
        self.controls = report.records(HERE / "controls.jsonl")
        self.row = projected(self.controls[0])

    def test_either_writer_result_is_a_portable_failure(self):
        for control, line in zip(self.controls, ("interrupted 2", "written 2"), strict=True):
            row = projected(control)
            with self.subTest(line=line):
                self.assertIn(line, [text for text, _ in row["observation"]["reports"]])
                self.assertEqual(set(replay.timing(row)), {"2"})
                self.assertEqual(report.trial(row, row["cpus"], 0, False, None, 0, {}), (MISMATCH, []))

    def test_all_recovery_orders(self):
        for result in ("written", "interrupted"):
            one, two = "interrupted 1", result + " 2"
            for pair in ((one, two), (two, one)):
                lines = ("interrupted 3", *pair, "stopped TimedOut 0")
                self.assertEqual(replay.first_outcome(lines), result)
                for i in range(len(lines)):
                    with self.assertRaises(ValueError):
                        replay.first_outcome(lines[:i])

    def test_missing_or_duplicate_result(self):
        reports = self.row["observation"]["reports"]
        for tail in (reports[:-1], [reports[0], reports[1], reports[1], reports[-1]]):
            self.row["observation"]["reports"] = tail
            with self.assertRaisesRegex(ValueError, "first mismatch"):
                replay.timing(self.row)

    def test_wrong_first_line(self):
        self.row["reports"]["2"]["line"] = "written 2"
        with self.assertRaisesRegex(ValueError, "different report"):
            replay.timing(self.row)

    def test_no_next_reader_or_restart(self):
        self.row["client"]["3"] = self.row["client"]["2"]
        with self.assertRaisesRegex(ValueError, "reader set"):
            replay.timing(self.row)
        del self.row["client"]["3"]
        self.row["verdict"]["restart"] = True
        with self.assertRaisesRegex(ValueError, "continued after"):
            replay.timing(self.row)

    def test_complete_body_and_eof_required(self):
        self.row["points"]["2"].pop()
        with self.assertRaisesRegex(ValueError, "milestone"):
            replay.timing(self.row)

    def test_recovery_cannot_extend_stop_allowance(self):
        for control in self.controls:
            for elapsed in (2000.1, 1800.0):
                with self.subTest(hold=control["hold"], elapsed=elapsed):
                    # One exceeds the allowance, one is after the capture ended.
                    control["observation"]["reports"][-1][1] = elapsed
                    with self.assertRaisesRegex(ValueError, "recovery times"):
                        replay.timing(projected(control))
                    with self.assertRaisesRegex(ValueError, "recovery times|common stop origin"):
                        report.traced(control)


class Extended(unittest.TestCase):
    def test_alternate_pairs(self):
        for reverse in (False, True):
            rows = colocated(reverse)
            self.assertEqual(len(rows), LIMIT + 4)
            self.assertEqual({(c, s) for _, c, s, _ in rows}, {(0, 0)})
            self.assertEqual([p for p, *_ in rows], ["before"]*2 + ["during"]*LIMIT + ["after"]*2)
            for index in range(2, LIMIT + 2, 2):
                a, b = rows[index:index+2]
                self.assertNotEqual(a[3], b[3])
                self.assertNotEqual(a[3], colocated(not reverse)[index][3])
            self.assertEqual(colocated(reverse, 1), rows[:3] + rows[-2:])

    def setUp(self):
        self.row = report.records(HERE / "one.jsonl")[10]
        self.assertEqual(self.row["phase"], "during")

    def check(self, boundary=True):
        r = self.row
        return report.trial(r, r["cpus"], 0, r["traced"], "during", 0,
                            dict.fromkeys(report.JOBS, 0), server=0, boundary=boundary)

    def test_exit_is_a_load_miss_even_after_success(self):
        self.row["after"]["blood"] = None
        self.assertEqual(self.check(), ("passed", ["blood exited during stop"]))
        with self.assertRaisesRegex(ValueError, "compiler clock"):
            self.check(boundary=False)

    def test_cannot_reappear(self):
        self.row["portable"]["2"]["after"]["rattle"] = None
        with self.assertRaisesRegex(ValueError, "returned after exit"):
            self.check()

    def test_no_affinity_after_exit(self):
        self.row["masks"]["blood"] = None
        with self.assertRaisesRegex(ValueError, "returned after exit"):
            self.check()
        for key in ("2", "3"):
            for name in ("before", "after"):
                self.row["portable"][key][name]["blood"] = None
        self.row["after"]["blood"] = None
        self.assertEqual(self.check(), ("passed", ["blood exited during stop"]))


class LateReport(unittest.TestCase):
    def setUp(self):
        self.rows = report.records(HERE / "late/two.jsonl")
        self.late = self.rows[15]

    def test_both_reports_but_shared_grace_missed(self):
        self.assertEqual(series(self.rows, True, late=True), [(16, replay.LATE_READS)])
        self.assertEqual(observer.visibility(self.late), "after")
        self.assertEqual([self.late["reports"][k]["line"] for k in ("2", "3")],
                         ["written 2", "written 3"])

    def test_cannot_relabel_as_a_pass(self):
        early = next(r for r in self.rows if r.get("phase") == "before" and not r["traced"])
        self.late["verdict"] = early["verdict"]
        with self.assertRaises(ValueError):
            replay.timing(self.late)

    def test_early_reports_are_not_evidence_of_late_delivery(self):
        early = next(r for r in self.rows if r.get("phase") == "before" and not r["traced"])
        early["verdict"] = self.late["verdict"]
        del early["portable"]["1"]
        with self.assertRaisesRegex(ValueError, "no late report"):
            replay.timing(early)

    def test_paused_writer_must_stay_paused(self):
        self.late["verdict"]["restart"] = True
        with self.assertRaisesRegex(ValueError, "continued after grace"):
            replay.timing(self.late)

    def test_observer_needed_a_complete_queued_line(self):
        [row] = report.records(HERE / "late/observer.jsonl")
        pin = self.rows[-1]["hosts"][0]
        observer.check(row, pin)
        self.assertEqual(observer.visibility(row), "before")
        for point in [*row["points"]["3"], row["reports"]["3"]]:
            point["pending"] = min(point["pending"], 9)
        with self.assertRaisesRegex(ValueError, "complete line"):
            observer.check(row, pin)
