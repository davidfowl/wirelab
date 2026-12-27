"""Check replay boundaries and disposable source changes, without opening sockets."""
import json
from pathlib import Path
from shutil import copyfile
from subprocess import check_output
from tempfile import TemporaryDirectory
import unittest

from .build import ROOT, STORE, adapt
from .report import SAVED, validate


class ResponseReuse(unittest.TestCase):
    def setUp(self):
        self.artifacts, *self.rows = map(json.loads, SAVED.read_text().splitlines())

    def test_native_observations_match_lean(self):
        output = check_output(["lean", "-DwarningAsError=true", "--run",
                               SAVED.with_name("Reuse.lean")], text=True, timeout=90)
        self.assertEqual(output, SAVED.with_name("capacity.txt").read_text())

    def test_all_six_orders(self):
        validate(self.artifacts, self.rows)
        self.assertEqual(len(self.rows), 36)
        self.assertEqual(sum(r["requests"] for r in self.rows), 1080000)
        for case in ("64 KiB", "3 B"):
            orders = {tuple(row["mode"] for row in self.rows
                            if row["trial"] == i and row["case"] == case)
                      for i in range(1, 7)}
            self.assertEqual(len(orders), 6)

    def test_incomplete_or_reordered(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1], self.rows[::-1]):
            with self.assertRaises(ValueError):
                validate(self.artifacts, rows)

    def test_lost_work_or_clock(self):
        for field, value in (("client_ns", 0), ("cpu_ns", 0), ("requests", 19999),
                             ("outer_ns", 1), ("mode", "worker")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(self.artifacts, [dict(self.rows[0], **{field: value}), *self.rows[1:]])

    def test_replay_cannot_infer_capacity(self):
        # A plausible positive driver clock can be changed without altering
        # the server sample. Only the native callback checks allocation reuse.
        validate(self.artifacts, [dict(self.rows[0], client_ns=1), *self.rows[1:]])

    def test_stale_control_changes_only_clear(self):
        with TemporaryDirectory() as tmp:
            copies = []
            for mode in ("ok", "stale"):
                root = Path(tmp) / mode
                lib = Path("src/blood")
                for path in (lib / "room.blood", lib / "listener.blood", lib / "shutdown.blood",
                             lib / "application.blood", STORE / "main.blood"):
                    (root / path.parent).mkdir(parents=True, exist_ok=True)
                    copyfile(ROOT / path, root / path)
                adapt(root, stale=mode == "stale")
                copies.append((root / lib / "application.blood").read_text())
                with self.assertRaises(ValueError):
                    adapt(root)
            self.assertNotEqual(*copies)
            self.assertEqual(copies[0].replace("res.body.clear()", ""), copies[1])
            finish = copies[0].index("finish_write(until, flush)?")
            clear = copies[0].index("res.body.clear()")
            self.assertLess(finish, clear)
            self.assertIn("res.body.cap() <= 65536", copies[0][finish:clear])
