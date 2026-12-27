"""Challenge actual captures and check strict inherited budgets."""
from unittest import TestCase
from unittest.mock import patch

from . import run


class Packed(TestCase):
    def setUp(self):
        self.rows = run.replay.archive(run.HERE)

    def events(self, arm, name="line"):
        return next(r["events"] for r in self.rows if (r["variant"], r["case"]) == (arm, name))

    def test_archive(self):
        run.check(self.rows)

    def test_wide(self):
        self.events("packed")[:] = self.events("cursor")
        with self.assertRaisesRegex(ValueError, "layout"):
            run.check(self.rows)

    def test_lost_offset(self):
        self.events("packed")[:] = self.events("forget")
        with self.assertRaisesRegex(ValueError, "restored cursor"):
            run.check(self.rows)

    def test_recopy(self):
        self.events("packed")[:] = self.events("recopy")
        with self.assertRaisesRegex(ValueError, "handoff copy"):
            run.check(self.rows)

    def test_reused_cursor(self):
        self.events("packed", "pipeline")[2][1] = 35
        with self.assertRaisesRegex(ValueError, "restored cursor"):
            run.check(self.rows)

    def test_split(self):
        self.events("packed", "bytes")[0][5] += 1
        with self.assertRaisesRegex(ValueError, "receive split"):
            run.check(self.rows)

    def test_extra_room(self):
        for arm in ("copy", "recopy"):
            with self.subTest(arm=arm):
                cut = self.events(arm)[100]
                cut[-1] += 1
                with self.assertRaisesRegex(ValueError, "capacity"):
                    run.check(self.rows)
                cut[-1] -= 1

    def test_oversized_allocation(self):
        self.events("packed")[2][-1] *= 2
        with self.assertRaisesRegex(ValueError, "capacity"):
            run.check(self.rows)

    def test_probe_at_limit(self):
        with run.plain():
            data = run.measurements(run.HERE)
            row = next(r for r in data["apart"] if r["arm"] == "cursor" and r["case"] == "fragments")
            row["periods"][0][1] = run.timing.TARGET
            with self.assertRaisesRegex(ValueError, "probe"):
                run.timing.check(data, run.PINS)

    def test_inconsistent_build(self):
        with run.plain():
            data = run.measurements(run.HERE)
            for series in data.values():
                for row in series:
                    if run.timing.BUILD[row["arm"]] == "packed":
                        row["binary"] = "1"*64
            with patch.object(run.timing, "archive", return_value=data):
                with self.assertRaisesRegex(ValueError, "guard build"):
                    run.measurements(run.HERE)

    def test_failed_guard(self):
        with run.plain():
            logs = (run.HERE / "guards.log").read_text().replace("130 splits", "129 splits")
            with patch.object(run.Path, "read_text", return_value=logs):
                with self.assertRaisesRegex(ValueError, "half and splits"):
                    run.measurements(run.HERE)
