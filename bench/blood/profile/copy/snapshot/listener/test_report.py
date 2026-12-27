"""Check the archived observation and challenge replay separately."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ..pressure import incomplete
from .build import ROOT, STORE, adapter
from .report import SAVED, on_time, report, validate
from .run import CONTROL, SIZE, WINDOW


class Listener(unittest.TestCase):
    def setUp(self):
        self.manifest, *self.rows = map(json.loads, SAVED.read_text().splitlines())

    def test_archived_results(self):
        repeat, *rows = map(json.loads, SAVED.with_name("repeat.jsonl").read_text().splitlines())
        merged, *extra = map(json.loads, SAVED.with_name("integrated.jsonl").read_text().splitlines())
        validate(self.manifest, self.rows)
        validate(repeat, rows)
        validate(merged, extra)
        self.assertEqual(self.manifest["binary"], repeat["binary"])
        self.assertNotEqual(self.manifest["binary"], merged["binary"])
        for row in self.rows + rows + extra:
            self.assertEqual(row["effective"], 4 * SIZE if row["requested"] else 16384)
            large = row["size"] > SIZE
            blocked = large or (row["size"] == SIZE and row["requested"] == 0)
            self.assertEqual(on_time(row), row["count"] < 8 or not blocked)
            for pair in row["queues"]:
                self.assertEqual(incomplete(pair, row["size"]), blocked)
            if row["size"] == CONTROL:
                self.assertEqual(sum(tx for tx, _ in row["queues"]), 0)

    def test_clamped_listener(self):
        for row in self.rows:
            row["effective"] = 16384
        with TemporaryDirectory() as work, redirect_stdout(StringIO()) as log:
            path = Path(work) / "trials.jsonl"
            path.write_text("\n".join(map(json.dumps, [self.manifest, *self.rows])))
            report(path)
            self.assertIn("no listener setting difference", log.getvalue())

    def test_changed_schedule_or_missing_peer(self):
        for altered in (self.rows[:-1], self.rows[::-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                validate(self.manifest, altered)
        self.rows[-1]["queues"].pop()
        with self.assertRaises(ValueError):
            validate(self.manifest, self.rows)

    def test_invalid_fields_and_placement(self):
        for key, v in (("server_ns", True), ("client_ns", 0), ("complete_ns", 1),
                       ("complete_ns", self.rows[0]["wake_ns"] + 1), ("wake_ns", WINDOW - 1),
                       ("effective", 42), ("sent_ns", -1), ("settings", [[1, 1]] * 8)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate(self.manifest, [dict(self.rows[0], **{key: v}), *self.rows[1:]])

    def test_boundary_independent_of_late_wakeup(self):
        row = max(self.rows, key=lambda r: r["wake_ns"])
        for when, ok in ((WINDOW, True), (WINDOW + 1, False), (None, False)):
            self.assertEqual(on_time(dict(row, complete_ns=when)), ok)

    def test_adapter_keeps_handler_and_defaults(self):
        store = (ROOT / STORE / "main.blood").read_text()
        activation = (ROOT / "tests/library/activation/blood/main.blood").read_text()
        result = adapter(store, activation)
        self.assertTrue(result.startswith(store.split("pub fn main()")[0]))
        self.assertIn("wire.ServerOptions { port: 0, backlog: 0 }", result)
        self.assertIn("wire.listen_on_gracefully(move listener, options, app, control, 10000)", result)
        with self.assertRaises(ValueError):
            adapter(store, activation.replace("workers: 1", "workers: 2"))


if __name__ == "__main__":
    unittest.main()
