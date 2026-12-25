"""Keep host-side timing evidence separate from the portable verdict."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from tests.server.shutdown.read_origin.run import MS, cases, check, replay

HERE = Path(__file__).resolve().parent
CASES = list(cases())


def rows():
    return list(map(json.loads, (HERE / "first.jsonl").read_text().splitlines()))


class Checks(unittest.TestCase):
    def test_original_misses_remain(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(replay(HERE / "first.jsonl"), [9, 11])
        for i in (9, 11):
            row = rows()[i]
            row["result"] = dict(restart=True, read_ms=1000, stop_ms=500)
            row["error"] = None
            with self.assertRaises(ValueError):
                check(row, CASES[i])

    def test_ambiguous_readiness(self):
        for i in (13, 17):
            early, normal = rows()[i:i+2]
            self.assertLess(check(early, CASES[i]), 950)
            self.assertGreaterEqual(check(normal, CASES[i+1]), 950)
            early["host"] = normal["host"]
            with self.assertRaises(ValueError):
                check(early, CASES[i])

    def test_late_publication_is_not_observer_evidence(self):
        for i in (15, 19):
            row = rows()[i]
            row["host"]["published"] = row["client"]["paused"] + 1350 * MS
            with self.assertRaisesRegex(ValueError, "not localized"):
                check(row, CASES[i])

    def test_incomplete_control(self):
        for i in (12, 13, 15):
            row = rows()[i]
            row["error"] = "TimeoutError: waiting for failed"
            with self.assertRaises(ValueError):
                check(row, CASES[i])

    def test_cannot_claim_catch_without_trace(self):
        for i in (12, 16):
            self.assertIsNone(check(rows()[i], CASES[i]))

    def test_no_missing_trials(self):
        with tempfile.TemporaryDirectory() as work, redirect_stdout(StringIO()):
            path = Path(work) / "removed.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows()[:-1]))
            with self.assertRaises(ValueError):
                replay(path)

    def test_observer_diagnostics(self):
        for index, message in ((13, "TimeoutError: inconclusive: observer resumed 1.0 ms after the deadline during body deadline (host)"),
                               (15, "TimeoutError: body deadline extended to 1.0 ms")):
            row = rows()[index]
            row["error"] = message
            with self.assertRaises(ValueError):
                check(row, CASES[index])

    def test_missing_silence(self):
        for i in (0, 9, 15, 19):
            with self.subTest(i=i):
                row = rows()[i]
                client = row["client"]
                client["returned"] = client["sent"] + 950 * MS - 1
                with self.assertRaisesRegex(ValueError, "silence"):
                    check(row, CASES[i])

    def test_conflicting_origin(self):
        for i in (13, 14, 17, 18):
            with self.subTest(i=i):
                row = rows()[i]
                prefix = row["error"].rsplit(", ", 1)[0]
                row["error"] = prefix + ", 0.1 ms since origin)"
                with self.assertRaisesRegex(ValueError, "since origin"):
                    check(row, CASES[i])

    def test_impossible_stop(self):
        for stop in (True, 0.1):
            row = rows()[0]
            row["result"]["stop_ms"] = stop
            with self.assertRaises(ValueError):
                check(row, CASES[0])
        row = rows()[0]
        row["host"]["stopping"] = row["client"]["paused_hi"] + 1
        with self.assertRaises(ValueError):
            check(row, CASES[0])

    def test_repeat(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(replay(HERE / "repeat.jsonl"), [])

    def test_new_reader(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(replay(HERE / "refresh.jsonl"), [])
            self.assertEqual(replay(HERE / "integration.jsonl"), [])
        current = json.loads((HERE / "refresh.jsonl").read_text().splitlines()[0])
        self.assertNotEqual(current["hashes"]["Http11.dll"], rows()[0]["hashes"]["Http11.dll"])

    def test_uninstrumented_runs(self):
        libraries = []
        for name in ("plain.jsonl", "plain-refresh.jsonl", "plain-integration.jsonl"):
            records = list(map(json.loads, (HERE / name).read_text().splitlines()))
            for row, case in zip(records, CASES[:12], strict=True):
                self.assertEqual((row["phase"], row["pair"], row["busy"]), case[:3])
                self.assertEqual(row["hashes"], records[0]["hashes"])
                self.assertEqual(row["cpu"], records[0]["cpu"])
                self.assertIsNone(row["error"])
                self.assertIs(row["result"]["restart"], True)
                self.assertTrue(0 < row["result"]["read_ms"] <= 1350)
                self.assertTrue(0 < row["result"]["stop_ms"] <= 6000)
            libraries.append(records[0]["hashes"]["Http11.dll"])
        self.assertNotEqual(libraries[0], libraries[1])
        self.assertEqual(len(set(libraries)), 3)
