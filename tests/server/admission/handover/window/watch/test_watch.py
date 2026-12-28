from hashlib import sha256
from pathlib import Path
import subprocess
import unittest

from . import replay
from .batch.build import patch
from .batch.qualification.parked.cadence.build import pins
from .boundary import function
from .build import ROOT, policy
from .run import passed


ORIGINAL = Path(__file__).parent / "batch/qualification/room.original"


class WatchTests(unittest.TestCase):
    def test_complete_archives(self):
        runs, repeat = replay.review(replay.HERE)
        self.assertEqual((56, 4), (len(runs), len(repeat)))
        failures = [(r["case"], r["policy"]) for r in runs if not passed(r["case"], r)]
        self.assertCountEqual([("return", "current"), ("shift", "current"), ("return", "long")] * 2
                              + [("cost", "current")], failures)
        self.assertTrue(all(passed("cost", r) for r in repeat))
        for name, replies, timely in (("current", 0, 12), ("bounded", 10, 12), ("long", 10, 10)):
            waves = [w for r in runs if r["policy"] == name for w in r.get("waves", [])]
            returns = [w for w in waves if w["delay_ms"]]
            self.assertEqual(len(returns), 10)
            self.assertEqual(sum("reuse_reply_ns" in w for w in returns), replies)
            self.assertEqual(sum(w["waiter_ok"] for w in waves), timely)
            if name == "current":
                self.assertTrue(all(w["received_ns"] < w["reuse_send_ns"] for w in returns))

    def test_no_forgiven_deadline(self):
        row = next(r for r in replay.read(replay.HERE / "watch.jsonl")
                   if r["case"] == "return" and r["policy"] == "long")
        wave = row["waves"][0]
        self.assertFalse(wave["waiter_ok"])
        wave["passed"] = wave["waiter_ok"] = True
        with self.assertRaisesRegex(ValueError, "waiter verdict"):
            replay.clients(wave)

    def test_no_erased_loss(self):
        row = next(r for r in replay.read(replay.HERE / "watch.jsonl")
                   if r["case"] == "cost" and r["lost"])
        row.update(lost=0, error=None)
        with self.assertRaisesRegex(ValueError, "reconnect accounting"):
            replay.check_cost(row)

    def test_recheck_and_identity(self):
        for field, reason in ((0, "recheck"), (1, "interval")):
            row = replay.read(replay.HERE / "events.jsonl")[0]
            if field == 0:
                row["events"].pop(-2)
            else:
                row["events"][-1][field] += 1
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, reason):
                replay.diagnostic(row, [])

    def test_actual_veto(self):
        decisions = []
        replay.diagnostic(replay.read(replay.HERE / "events.jsonl")[0], decisions)
        triple, _ = next(d for d in decisions if d[1] == 0)
        with self.assertRaisesRegex(ValueError, "Lean disagrees"):
            replay.check_decisions([(triple, 1)])

    def baseline(self):
        # The historical patch expects the watcher before #396 changed
        # reply accounting. Disposable builds supply their own preimage.
        if ORIGINAL.exists():
            data = ORIGINAL.read_bytes()
        else:
            data = subprocess.check_output(
                ["git", "show", "e97c19116c06a5eaff883df6c3e7c0f90c47b65a:src/blood/room.blood"],
                cwd=ROOT)
        self.assertEqual(sha256(data).hexdigest(), pins(data.decode()).source)
        return data.decode()

    def test_patch_leaves_final_poll_alone(self):
        source = self.baseline()
        self.assertEqual(source, policy(source, "current"))
        for name in ("bounded", "long"):
            candidate = policy(source, name)
            self.assertEqual(source.split("priv fn give_up(")[1].split("priv fn longest(")[0],
                             candidate.split("priv fn give_up(")[1].split("priv fn longest(")[0])
            self.assertEqual(2, candidate.count("longest(table, now, quiet, moved)"))

    def test_refill_keeps_final_poll(self):
        source = self.baseline()
        refill = patch(source, wide=True)
        live = (ROOT / "src/blood/room.blood").read_text()
        if ORIGINAL.exists():
            self.assertEqual(live, refill)
        self.assertEqual(sha256(refill.encode()).hexdigest(), pins(source).refill)
        poll = function(source, "give_up")
        self.assertEqual(sha256(poll.encode()).hexdigest(),
                         "862f10c7f0e25493d5ccf0e4e9dc82593d0f0fc520bab5c52cad00ae55319f65")
        self.assertEqual(poll, function(refill, "give_up"))
        self.assertEqual(poll, function(live, "give_up"))
        self.assertEqual(2, refill.count("longest(table, now, quiet, moved)"))
