"""Check the pressure replay without starting either application or nginx."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from . import pressure

HERE = Path(__file__).parent


class PressureReplay(TestCase):
    def setUp(self):
        self.rows = json.loads((HERE / "pressure.json").read_bytes())
        self.rollback = self.rows[1]
        self.attempts = self.rollback["attempts"]

    def test_both_directions(self):
        self.assertEqual([row["observer"] for row in self.rows], ["a44bcd93be13060b2ddfc24675552d7ccd24a370"] * 2)
        text = pressure.validate(self.rows)
        self.assertEqual(text, (HERE / "pressure.trace").read_text())
        self.assertEqual(text.count("from scenario 1 seed 0"), 2)
        self.assertLess(text.index("promotion"), text.index("rollback"))
        with self.assertRaises(ValueError):
            pressure.validate(self.rows[:1])
        self.rollback["builds"].reverse()
        with self.assertRaisesRegex(ValueError, "build"):
            pressure.validate(self.rows)

    def test_failed_or_incomplete_capture(self):
        for changes in (dict(failure="ValueError"), dict(checked_after=False)):
            with patch.dict(self.rollback, changes), self.assertRaisesRegex(ValueError, "unfinished"):
                pressure.validate(self.rows)

    def test_pressure_at_loss(self):
        step = self.rollback["step"]
        for field in ("held_before_loss", "before_free", "after_free", "remaining_free", "returned_free"):
            with self.subTest(field=field), patch.dict(step, {field: step[field] + 2}):
                with self.assertRaisesRegex(ValueError, "pressure credit"):
                    pressure.validate(self.rows)
        step["before"] = step["lost"]
        with self.assertRaisesRegex(ValueError, "pressure order"):
            pressure.validate(self.rows)

    def test_forwarded_refusal(self):
        self.attempts[1] = self.attempts[1].replace("REJECTED - -", "PASSED 127.0.0.1:1 503")
        with self.assertRaisesRegex(ValueError, "refusal"):
            pressure.validate(self.rows)

    def test_duplicate_instead_of_last_post(self):
        self.attempts[-1] = self.attempts[-2]
        with self.assertRaisesRegex(ValueError, "upload identity"):
            pressure.validate(self.rows)

    def test_wrong_generation(self):
        self.attempts[-1] = self.rollback["workers"][0] + " " + self.attempts[-1].split(" ", 1)[1]
        with self.assertRaisesRegex(ValueError, "pressure worker"):
            pressure.validate(self.rows)

    def test_both_origins_must_balance_separately(self):
        old, new = self.rollback["outcomes"]
        old["Completed"] += 1
        new["Completed"] -= 1
        with self.assertRaisesRegex(ValueError, "completion"):
            pressure.validate(self.rows)

    def test_unaccounted_poll(self):
        fill = self.rollback["step"]["fill"]
        fill.insert(0, fill[-1] + 2)
        with self.assertRaisesRegex(ValueError, "completion"):
            pressure.validate(self.rows)


class ActivationReplay(TestCase):
    def test_controls(self):
        from . import activation

        record = json.loads((HERE / "activation.json").read_bytes())
        self.assertEqual(record["observer"], "f3c1bffee79d3d523e9a25acd1a0895e19dee444")
        self.assertEqual(record["before"][activation.PAIR[0]]["Activation.dll"],
                         "2643816927ec145435bdcbb1e17c7e0174e8a1249f1d0c0aba407fb93425c1f8")
        activation.validate(record)
        retained, rebound = record["trials"][:2]
        for item, change in (
            (record, {"trials": record["trials"][:-1]}),
            (retained["full"], {"depth": 1}),
            (retained, {"queued": ["B", "reset"]}),
            (rebound, {"queued": ["B", "B"]}),
            (rebound, {"same": True}),
            (record["before"][activation.PAIR[0]], {"Http11.dll": "0" * 64}),
            (record["after"][activation.PAIR[1]], {"Activation.dll": "0" * 64}),
        ):
            with self.subTest(change=change), patch.dict(item, change), self.assertRaises(ValueError):
                activation.validate(record)
