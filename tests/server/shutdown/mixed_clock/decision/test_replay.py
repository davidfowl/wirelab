"""Controlled changes to the #235 task and transport observations."""
import json
from pathlib import Path
import unittest

from .replay import controls, classify, native, PENDING, SUCCESS

HERE = Path(__file__).parent


def archive():
    return list(map(json.loads, (HERE / "controls.jsonl").read_text().splitlines()))


class DecisionTests(unittest.TestCase):
    def test_opposite_results(self):
        rows = archive()
        self.assertEqual(controls(rows), dict(none=2, report=2, check=2, commit=2, lease=2))
        fail, success = rows[1:3]
        self.assertEqual(fail["verdict"], success["verdict"])
        for r in fail, success:
            self.assertEqual(r["decision"]["status"], PENDING)
        self.assertNotEqual(fail["decision"]["final"], success["decision"]["final"])

    def test_callback_order(self):
        r = archive()[2]
        r["decision"]["checked"] = r["decision"]["end"] + 1
        with self.assertRaises(ValueError):
            classify(r)

    def test_socket_retired_before_post_check_sample(self):
        r = archive()[2]
        r["reads"]["2"]["eof"] = r["decision"]["end"] - 1
        with self.assertRaisesRegex(ValueError, "unordered timestamps"):
            classify(r)

    def test_terminal_state(self):
        r = archive()[1]
        r["decision"]["status"] = SUCCESS
        with self.assertRaisesRegex(ValueError, "terminal result"):
            classify(r)

    def test_read_before_ack(self):
        r = archive()[4]
        r["received"] = r["reads"]["2"]["eof"] - 1
        with self.assertRaises(ValueError):
            classify(r)

    def test_pending_until_ack(self):
        r = archive()[4]
        r["decision"]["receipt"] = SUCCESS
        with self.assertRaisesRegex(ValueError, "already completed"):
            classify(r)

    def test_successful_check_not_inferred(self):
        r = archive()[2]
        r["decision"]["passed"] = 0
        with self.assertRaisesRegex(ValueError, "disagrees with check"):
            classify(r)

    def test_missing_trial(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            controls(archive()[:-1])

    def test_native(self):
        rows = list(map(json.loads, (HERE / "native.jsonl").read_text().splitlines()))
        self.assertEqual(native(rows), ["passed", "passed", "order 3", "passed"])
        third = rows[2]["writers"][2]
        self.assertEqual((third["sent"], third["cancelled"], third["written"]), (1, 1, 0))
        self.assertEqual(rows[2]["reads"]["3"]["bytes"], 16 * 1024 * 1024)
        stamp = rows[2]["portable"]["3"]
        stamp["after"]["blood"] = stamp["before"]["blood"]
        with self.assertRaisesRegex(ValueError, "compiler progress"):
            native(rows)

    def test_failed_stop_survives_successful_builds(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        from . import native as driver

        rows = list(map(json.loads, (HERE / "native.jsonl").read_text().splitlines()))
        out = StringIO()
        with (patch.object(driver, "theorem", return_value=(["rattle"], {})),
              patch.object(driver.subprocess, "Popen") as start,
              patch.object(driver.build_load, "measure", side_effect=rows),
              redirect_stdout(out)):
            start.return_value.__enter__.return_value.wait.return_value = 0
            self.assertFalse(driver.run(None, HERE, {}, len(rows)))
        self.assertEqual(list(map(json.loads, out.getvalue().splitlines())), rows)


class ThirdWriterTests(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "third.jsonl").read_text().splitlines()))

    def test_controls(self):
        from .replay import allowed
        self.assertEqual(allowed(), {"0000", "1100", "1111"})
        self.assertEqual(controls(self.rows, third=True),
                         {"none": 2, "third-before": 2, "third-after": 2, "last": 2, "check": 2})
        earlier, later = self.rows[1:3]
        self.assertEqual(earlier["verdict"], later["verdict"])
        for row in (earlier, later):
            self.assertEqual(row["third"]["status"], PENDING)
            self.assertEqual(row["reads"]["3"]["bytes"], 16 * 1024 * 1024)
        self.assertNotEqual(earlier["third"]["final"], later["third"]["final"])

    def test_native_requires_third(self):
        rows = list(map(json.loads, (HERE / "native-both.jsonl").read_text().splitlines()))
        self.assertEqual(native(rows, 6, third=True), ["passed"] * 6)
        del rows[-1]["third"]
        with self.assertRaisesRegex(ValueError, "missing third decision"):
            native(rows, 6, third=True)

    def test_legacy_trace_cannot_supply_third_decision(self):
        rows = list(map(json.loads, (HERE / "native.jsonl").read_text().splitlines()))
        with self.assertRaisesRegex(ValueError, "missing third decision"):
            native(rows, third=True)

    def test_no_check_after_transport_failure(self):
        row = self.rows[4]
        self.assertEqual(row["writers"][2]["sent"], 0)
        row["third"].update(checking=1, checked=2)
        with self.assertRaisesRegex(ValueError, "joined rule"):
            classify(row)

    def test_incomplete_check(self):
        row = self.rows[1]
        row["third"]["checked"] = 0
        with self.assertRaisesRegex(ValueError, "incomplete check"):
            classify(row)

    def test_cancellation_precedes_success(self):
        row = self.rows[2]
        row["third"]["cancelledAtCheck"] = 1
        with self.assertRaisesRegex(ValueError, "observing cancellation"):
            classify(row)

    def test_failed_check_cannot_be_success(self):
        row = self.rows[1]
        row["writers"][2]["written"] = 1
        row["third"]["final"] = SUCCESS
        with self.assertRaisesRegex(ValueError, "joined rule"):
            classify(row)

    def test_shift_callback_before_second_sample(self):
        row = self.rows[1]
        row["third"]["start"] = row["decision"]["end"] - 1
        with self.assertRaisesRegex(ValueError, "unordered timestamps"):
            classify(row)

    def test_eof_during_post_check_hold(self):
        row = self.rows[2]
        row["reads"]["3"]["eof"] = row["writers"][0]["printed"] - 1
        with self.assertRaisesRegex(ValueError, "unordered timestamps"):
            classify(row)

    def test_second_return_before_both_samples(self):
        row = self.rows[4]
        row["third"]["end"] = row["writers"][1]["returning"] + 1
        with self.assertRaisesRegex(ValueError, "unordered timestamps"):
            classify(row)
