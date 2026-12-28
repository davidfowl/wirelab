"""Check the schedule, ownership claims, retained errors and admission guard."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from . import active, admission, terminal

HERE = Path(__file__).parent


class Trial(unittest.TestCase):
    def test_dispatch_and_exchange_are_separate(self):
        row = dict(wave_ns=[110_000_000, 110_000_000], dispatch_us=[0, 0, 110_000],
                   write_us=[1, 2, 3], exchange_us=[1, 2, 400])
        self.assertEqual(active.tails([row]), (2, 1, 0, 0, 110, .003, .4))
        row["dispatch_us"], row["exchange_us"] = row["exchange_us"], row["dispatch_us"]
        self.assertEqual(active.tails([row]), (2, 0, 0, 1, .4, .003, 110))

    def test_paired(self):
        with active.plan():
            sequence = list(active.trial.schedule())
            self.assertEqual(list(active.trial.schedule(True)), sequence[::-1])
            for i in range(8):
                self.assertEqual({name for _, name in sequence[i::8]}, set(active.ORDER))
            self.assertEqual(active.config("helpSingle"), ("helper", 4, "single"))
            self.assertEqual(active.config("helpSpread"), ("helper", 4, "spread"))
            self.assertEqual(active.config("single4"), ("guard", 4, "single"))

    def test_build_swap(self):
        lines = (HERE/"forward.jsonl").read_text().splitlines()
        with active.plan():
            groups = active.trial.read(lines)
            self.assertEqual(len(groups["helpSingle"]), 8)
            row = json.loads(lines[2])
            row["server_sha"] = active.PINS["guard"]
            lines[2] = json.dumps(row)
            with self.assertRaisesRegex(ValueError, "launch"):
                active.trial.read(lines)

    def test_helper_pin_is_not_interchangeable(self):
        lines = (HERE/"forward.jsonl").read_text().splitlines()
        with active.plan("reserve"):
            with self.assertRaisesRegex(ValueError, "launch"):
                active.trial.read(lines)
            row = json.loads((HERE/"terminal.json").read_text())
            with self.assertRaisesRegex(ValueError, "replies"):
                terminal.check(row, "reserve")

    def test_terminal(self):
        with admission.pinned():
            row = json.loads((HERE/"terminal.json").read_text())
            self.assertEqual(terminal.check(row), {"sit": 26, "leave": 26})
            event = row["events"][0]
            row["events"].append(event)
            with self.assertRaisesRegex(ValueError, "duplicate token"):
                terminal.check(row)
            name, source, owner, token, result = event.split()
            row["events"][-1] = " ".join([name, owner, owner, token, result])
            with self.assertRaisesRegex(ValueError, "direction"):
                terminal.check(row)
            row["events"] = [event]
            with self.assertRaisesRegex(ValueError, "missing terminal"):
                terminal.check(row)

    def test_first_terminal_kept(self):
        row = json.loads((HERE/"first-write.json").read_text())
        with self.assertRaisesRegex(ValueError, "400 Bad Request"):
            terminal.check(row)

    def test_refund_and_ownership(self):
        lines = (HERE/"admission.jsonl").read_text().splitlines()
        with admission.pinned(), patch.object(admission.admission, "ARMS", ("guard", "helper")):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(admission.replay(lines), 0)
                for i in (2, 3):
                    altered = lines.copy()
                    row = json.loads(altered[i])
                    row["marks"] = [mark for mark in row["marks"] if mark[2] != "refund"]
                    altered[i] = json.dumps(row)
                    self.assertEqual(admission.replay(altered), 1)
                row = json.loads(lines[-1])
                row["closed"][-1] += 1
                lines[-1] = json.dumps(row)
                self.assertEqual(admission.replay(lines), 1)
            self.assertEqual(out.getvalue().count("refund"), 2)
            self.assertIn("wrong set of closed clients", out.getvalue())
