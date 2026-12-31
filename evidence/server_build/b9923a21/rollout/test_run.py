"""Check the exact release pair, schedule and measurement boundaries without a VM."""
from unittest import TestCase
from unittest.mock import patch

from . import run as test


class Rollout(TestCase):
    def test_selected_apps(self):
        old, new = test.targets()
        test.edge.distinct(old.record, old.digest, new)
        self.assertEqual(new.identity()["probe_revision"], test.PROBE)
        self.assertEqual(new.digest, "8def3630f027d09c3993e1ec4a4dd894ecd1081064c460335f6e4262fdc6f736")
        self.assertEqual(old.digest, "307d336265ded9102fbe69339db432306676ded3d12797a0d43a98f88ec30ce8")

    def setUp(self):
        self.row = dict(seconds=720, rate=200, switches=[], samples=[])

        def record(event, first, tick, count=1):
            readings = [dict(identity=dict(pid=i + 10, group_inode=i + 100)) for i in range(first, first + count)]
            self.row["samples"].append(dict(event=event, first=first, begin=tick, end=tick, readings=readings))

        record("baseline", 0, 0)
        for sec in range(30, 720, 30):
            base = sec * 10**9
            first = len(self.row["switches"])
            record("window", first, base)
            if sec in (30, 660):
                order = ("launch", "ready", "held", "reload", "first", "fresh", "released", "exited", "stopped")
                step = {name: base + 10 * i for i, name in enumerate(order)}
                step.update(free=32 << 20, steady_replies=4)
                self.row["switches"].append(step)
                for event in ("ready", "held", "fresh", "exited"):
                    record(event, first, step[event] + 2, 2)
        record("end", 2, 720 * 10**9)

    def test_switch_order(self):
        test.schedule(self.row)
        for key in ("released", "stopped", "launch", "free", "steady_replies"):
            with self.subTest(key=key), patch.dict(self.row["switches"][1], {key: 0}):
                with self.assertRaises(ValueError):
                    test.schedule(self.row)

    @patch.object(test.samples, "validate")
    def test_three_distinct_processes(self, validate):
        test.measurements(self.row)
        self.assertEqual([len(call.args[0]) for call in validate.call_args_list], [6, 29, 6])
        for row in self.row["samples"]:
            for reading in row["readings"]:
                if reading["identity"]["pid"] == 12:
                    reading["identity"]["group_inode"] = 100
        with self.assertRaisesRegex(ValueError, "reused"):
            test.measurements(self.row)

    def test_missing_process(self):
        self.row["samples"][3]["readings"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete overlap"):
            test.measurements(self.row)

    def test_mistimed_reading(self):
        self.row["samples"][3]["end"] = self.row["switches"][0]["reload"] + 1
        with self.assertRaisesRegex(ValueError, "outside overlap"):
            test.measurements(self.row)


class GenerationOutcomes(TestCase):
    def setUp(self):
        from bench.soak.origin.outcomes import COMMON
        zero = dict.fromkeys(COMMON | {"HandlerTimeout"}, 0)
        self.counts = [dict(zero, Completed=n) for n in (12, 23, 31)]
        self.steps = [dict(credit_queries=2), dict(credit_queries=3)]
        self.report = dict(attempts=[10, 20, 30], outcomes=self.counts, switches=self.steps)

    def test_both_apps_report_outcomes(self):
        old, new = test.targets(test.RC9)
        test.edge.distinct(old.record, old.digest, new)
        self.assertEqual(old.digest, "e9156a8b7b58dbf283080b8f78bba94b632deb5767b23646350259e86d640442")
        self.assertEqual(new.identity(), test.targets()[1].identity())
        for app in (old, new):
            self.assertEqual(app.record["outcome_args"], ["64", "33554432", "--outcomes"])

    def test_each_generation_owns_its_checks(self):
        test.check_outcomes(self.report)
        old, middle, fresh = self.counts
        for records in ([fresh, middle, old], [old, middle], [old, middle, middle],
                        [dict(old, Completed=11), middle, dict(fresh, Completed=32)]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                test.check_outcomes(dict(self.report, outcomes=records))

    def test_missing_or_failed_outcome(self):
        for i, row in enumerate(self.counts):
            with self.subTest(i=i), patch.dict(row), self.assertRaises(ValueError):
                del row["HandlerTimeout"]
                test.check_outcomes(self.report)
            for completed in (row["Completed"], row["Completed"] - 1):
                with self.subTest(i=i, completed=completed), patch.dict(row, Completed=completed, Cancelled=1), \
                        self.assertRaises(ValueError):
                    test.check_outcomes(self.report)

    def test_credit_checks_must_be_recorded_on_each_outgoing_process(self):
        for i, step in enumerate(self.steps):
            with self.subTest(i=i), patch.dict(step), self.assertRaises(ValueError):
                del step["credit_queries"]
                test.check_outcomes(self.report)
            for queries in (0, 1, True, 2.0):
                # Even a balanced total cannot replace both the held and released observations.
                with self.subTest(i=i, queries=queries), patch.dict(step, credit_queries=queries), \
                        patch.dict(self.counts[i], Completed=self.report["attempts"][i] + int(queries)), \
                        self.assertRaises(ValueError):
                    test.check_outcomes(self.report)


class Retained(TestCase):
    def setUp(self):
        import json
        from . import replay
        self.replay = replay
        self.folder = replay.HERE
        self.report = json.loads((self.folder / "report.json").read_bytes())

    def test_rc6_report_has_only_the_middle_process(self):
        with self.assertRaises(ValueError):
            test.check_outcomes(self.report)

    def test_reject_another_application_or_edited_traffic(self):
        check = self.replay.check
        with self.assertRaisesRegex(ValueError, "changed offer record"):
            check(self.report, b"changed", "", 0)
        self.report["builds"][1]["probe_revision"] = test.RC10
        with self.assertRaisesRegex(ValueError, "wrong applications"):
            check(self.report, b"", "", 0)

    def test_refusal_cannot_be_charged_to_the_wrong_process(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            for name in ("restart.json", "restart.trace", "refusals.json"):
                (dest / name).write_bytes((self.folder / name).read_bytes())
            self.replay.check_restart(dest, self.report)
            p = dest / "refusals.json"
            data = json.loads(p.read_bytes())
            data["local"]["outcomes"]["Overloaded"] = 1
            data["upstream"]["outcomes"]["Overloaded"] = 0
            p.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "origin outcomes"):
                self.replay.check_restart(dest, self.report)
