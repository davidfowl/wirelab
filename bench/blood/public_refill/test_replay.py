"""Challenge the timing attribution and the public control migration."""
import ast
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path

from . import controls, replay, veto
from .build import PIN, seat


class Evidence(unittest.TestCase):
    def test_raw_results(self):
        self.assertEqual(replay.review(replay.HERE),
                         [(arm, phase, [8]) for arm in ("delay", "repeat") for phase in (0, 40)])

    def test_wrong_client_or_program(self):
        row = replay.pair.read(replay.HERE/"delay.jsonl")[0]
        for changes, reason in ((dict(sha256=replay.HELLO), "changed binary"),
                                (dict(reused=7), "missing survivor"),
                                (dict(kernel=row["kernel"][:-1]), "missing arrival")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                replay.delayed(dict(row, **changes), 0, [], [])

    def test_overdue_poll_cannot_substitute_for_second_pause(self):
        row = replay.pair.read(replay.HERE/"delay.jsonl")[0]
        events = row["events"]
        turn = next(e[1] for e in events if e[0] == "T")
        following = next(e[1] for e in events if e[0] == "N" and e[1] > turn)
        poll, = [e for e in events if e[:2] == ["P", turn]]
        poll[-1] = following - 1
        with self.assertRaisesRegex(ValueError, "missing post-poll delay"):
            replay.delayed(row, 0, [], [])

    def test_worker_after_warmup(self):
        for index, reason in ((0, "startup"), (8, "incumbent")):
            row = replay.pair.read(replay.HERE/"delay.jsonl")[0]
            owner = replay.pair.accepted(row["events"])[index]
            worker, = [e for e in row["events"] if e[0] == "W" and e[1:3] == owner[:2]]
            worker[3] = row["start"]
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, reason):
                replay.delayed(row, 0, [], [])

    def test_old_queue_fault_keeps_initial_observation(self):
        with TemporaryDirectory() as tmp:
            dest = veto.prepare(Path(tmp))
            room = (dest/"src/blood/room.blood").read_text()
            self.assertIn(".Ok(waiting) => .Some(waiting)", room)
            self.assertIn("pressure_hint(demand, state.noticed)", room)
            self.assertNotIn(" || !has_queued_peer(listener) {", room)
            self.assertEqual(controls.function(room, "give_up"),
                             controls.function(controls.original("src/blood/room.blood"), "give_up"))

    def test_fault_sites(self):
        with TemporaryDirectory() as tmp:
            dest = seat.prepare(Path(tmp), "refill", PIN)
            room, idle = [(dest/f"src/blood/{name}.blood").read_text() for name in ("room", "idle")]
            for bad in ((room+"\n", idle), (room, idle+"\n")):
                with self.assertRaisesRegex(ValueError, "different candidate"):
                    controls.adapt(*bad)
            controls.install(dest)
            tree = ast.parse((dest/controls.SCRIPT).read_text())
            changes, = [n.value for n in tree.body if isinstance(n, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == "CHANGES" for t in n.targets)]
            blood = changes.values[[key.value for key in changes.keys].index("blood")]
            self.assertEqual(len(blood.keys), 7)
            for key, entry in zip(blood.keys, blood.values, strict=True):
                with self.subTest(fault=key.value):
                    edits = entry.elts[:-1]
                    if key.value == "do not look for a waiting client":
                        self.assertEqual(len(edits), 6)
                    for file, old, new in zip(*[iter(edits)]*3, strict=True):
                        source = {"WATCH": room, "BLOOD": idle}[file.id]
                        self.assertEqual(source.count(old.value), 1)
                        self.assertNotEqual(old.value, new.value)
