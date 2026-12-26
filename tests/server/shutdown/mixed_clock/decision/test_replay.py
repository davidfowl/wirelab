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
