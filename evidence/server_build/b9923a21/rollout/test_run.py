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
