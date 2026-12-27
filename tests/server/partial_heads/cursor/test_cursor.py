"""Check saved offsets, native scan costs, model correspondence and timing controls."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import replay, timing


class Cursor(unittest.TestCase):
    def setUp(self):
        self.rows = replay.archive()
        self.line = next(r for r in self.rows if r["variant"] == "cursor")

    def test_observations(self):
        replay.check(self.rows)

    def test_narrow_cursor(self):
        compact = replay.archive(Path(__file__).with_name("compact"))
        replay.check(compact, timing.COMPACT)
        for a, b in zip(self.rows, compact, strict=True):
            self.assertEqual(a["events"], b["events"])

    def test_shortcut(self):
        rows = replay.archive(Path(__file__).with_name("short"))
        replay.check(rows, timing.SHORT)
        for stock, candidate in zip(rows[:4], rows[4:], strict=True):
            for a, b in zip(stock["events"], candidate["events"], strict=True):
                # Compare actual byte counts, parse decisions and layouts.
                # Only the backward scan and its derived start can differ.
                self.assertEqual(a[0], b[0])
                self.assertEqual(a[2:4], b[2:4])
                self.assertEqual(a[5:], b[5:])
                self.assertEqual(b[4], 0 if a[2] <= replay.MAX_LINE else a[4])
        rows[4]["events"][1][4] = 4
        with self.assertRaisesRegex(ValueError, "scanned bytes"):
            replay.check(rows, timing.SHORT)

    def test_counterexample(self):
        # The native control drops the cursor between visits. All saved
        # bytes and HTTP replies still matched in observe.py.
        for row in self.rows:
            if row["variant"] == "forget":
                with self.assertRaisesRegex(ValueError, "restored cursor"):
                    replay.check_head(row, original=True)

    def test_old_cost_with_new_answer(self):
        self.line["events"][1][4] = self.rows[0]["events"][1][4]
        with self.assertRaisesRegex(ValueError, "scanned bytes"):
            replay.check_head(self.line)

    def test_pipeline_reset(self):
        row = next(r for r in self.rows if r["variant"] == "cursor" and r["case"] == "pipeline")
        row["events"][2][1] = row["events"][1][3]
        with self.assertRaisesRegex(ValueError, "restored cursor"):
            replay.check_head(row)

    def test_lost_park(self):
        self.line["events"].pop()
        with self.assertRaisesRegex(ValueError, "cut count"):
            replay.check_head(self.line)

    def test_lean(self):
        # Check the native inputs and outputs on each distinct short
        # suffix. Long runs use repeated bytes and are checked in replay.
        guards = set()
        for row in self.rows:
            if row["variant"] != "cursor":
                continue
            events = iter(row["events"])
            for parts in replay.CASES[row["case"]]:
                after_cr = False
                for part in parts:
                    prior, start, _, saved, count, _, skip, *_ = next(events)
                    if len(part) < 100:
                        fresh = list(part)
                        actual = str(bool(skip)).lower()
                        guards.add(f"#guard LineCursor.step {prior} {start} {fresh} {actual} "
                                   f"== ({saved}, {count})")
                        guards.add(f"#guard (!LineCursor.exceeds {prior} {start} {len(part)} "
                                   f"{replay.MAX_LINE} && LineCursor.extendsLine "
                                   f"{str(after_cr).lower()} {fresh}) == {actual}")
                    after_cr = part.endswith(b"\r")
        self.assertGreater(len(guards), 2048)
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "Replay.lean"
            src.write_text(Path(__file__).with_name("Cursor.lean").read_text()
                           + "\n" + "\n".join(sorted(guards)))
            subprocess.run(["lean", "-DwarningAsError=true", src], check=True)


class Timing(unittest.TestCase):
    def setUp(self):
        self.data = timing.archive()

    def test_recordings(self):
        timing.check(self.data)

    def test_repeat(self):
        for name, pins in timing.DESIGNS.items():
            folder = Path(__file__).parent
            if name != "wide":
                folder /= name
            first = timing.archive(folder)
            repeat = timing.archive(folder / "repeat")
            timing.check(first, pins)
            timing.check(repeat, pins)
            for placement, rows in repeat.items():
                for a, b, control in zip(first[placement], rows, self.data[placement], strict=True):
                    self.assertEqual(a["binary"], b["binary"])
                    self.assertEqual(a.get("load"), b.get("load"))
                    self.assertEqual(a.get("load"), control.get("load"))
                    if a["arm"] in ("copy", "repeat"):
                        self.assertEqual(a["binary"], control["binary"])
                self.assertLess(first[placement][-1]["finish"], rows[0]["begin"])

    def test_prompt_branch_counts(self):
        rows = timing.read(Path(__file__).parent / "short/counts.jsonl")
        matrix = [(pin, place) for pin in timing.SHORT.values() for place in timing.PLACEMENT]
        self.assertEqual([(r["pin"], r["placement"]) for r in rows], matrix)
        loader = next(r["load"] for r in self.data["shared"] if r["case"] == "prompt")
        builds = {}
        for r in rows:
            self.assertEqual(r["load"], loader)
            self.assertEqual(builds.setdefault(r["pin"], r["binary"]), r["binary"])
            self.assertEqual(r["split"], [1, 1])
            self.assertEqual(r["requests"], timing.WARM + timing.COUNT)
            self.assertEqual((r["whole"], r["partial"]), (r["requests"], 0))
        self.assertEqual(len(set(builds.values())), 2)

    def test_strict_deadline(self):
        self.data["shared"][0]["periods"][0][1] = timing.TARGET
        with self.assertRaisesRegex(ValueError, "probe"):
            timing.check(self.data)

    def test_same_binary(self):
        row, other = self.data["apart"][:2]
        row["binary"] = other["binary"]
        with self.assertRaisesRegex(ValueError, "binary identity"):
            timing.check(self.data)
