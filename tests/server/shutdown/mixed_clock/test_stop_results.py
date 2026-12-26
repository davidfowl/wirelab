"""Do not turn complete bytes, a missing trial or an idle compiler into a pass."""
import json
from unittest import TestCase

from .stop_results import HERE, audit, load
from .third_check import verify
from .writer_two import progress


def archive(name):
    return list(map(json.loads, (HERE / name).read_text().splitlines()))


class StopResults(TestCase):
    def test_complete_episodes(self):
        first = audit(load(False), False)
        self.assertEqual((first.total(), first[12, "partial 3"], first[16, "late"]), (25, 2, 3))
        self.assertEqual(audit(load(True), True).total(), 20)

    def test_missing_stop_remains_unobserved(self):
        rows = load(True)
        self.assertEqual(audit(rows, True)[16, "partial 3 (stop unobserved)"], 1)
        short = rows[9]
        self.assertEqual(len(short["lines"]), 4)
        short["lines"].pop()
        with self.assertRaisesRegex(ValueError, "missing writer reports"):
            audit(rows, True)

    def test_incomplete_episode(self):
        rows = archive("incomplete.jsonl")
        with self.assertRaisesRegex(ValueError, "incomplete series"):
            audit(rows, True)
        counts = audit(rows, True, incomplete=True)
        self.assertEqual((counts[0, "pass"], counts[0, "late"], counts[0, "order 3"]), (3, 1, 1))
        verify(rows[-1])

    def test_full_body_can_be_cancelled(self):
        rows = archive("third_check.jsonl")
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row["hold"], "third-check")
            verify(row)
            row["writers"][2]["cancelled"] = 0
            with self.assertRaisesRegex(ValueError, "cancelled application write"):
                verify(row)

    def test_missing_dump_or_short_write(self):
        for key, reason in (("clock", "missing clocks"), ("bytes", "wrong prefix"),
                            ("report", "disagrees"), ("adapter", "changed adapter")):
            rows = load(False)
            short = rows[10]
            if key == "clock":
                del short["clock"]
            elif key == "bytes":
                short["reads"]["3"]["bytes"] += 1
            elif key == "report":
                short["writers"][2]["written"] = 1
            else:
                short["sha256"] = "0" * 64
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, reason):
                audit(rows, False)

    def test_portable_time_cannot_precede_eof(self):
        rows = load(False)
        rows[10]["observation"]["eof_ms"] = 0
        with self.assertRaisesRegex(ValueError, "portable EOF before read"):
            audit(rows, False)
        row = archive("third_check.jsonl")[0]
        row["observation"]["reports"][0][1] = 0
        with self.assertRaisesRegex(ValueError, "portable report order"):
            verify(row)

    def test_failed_schedule_cannot_restart(self):
        rows = load(False)
        rows[10]["verdict"]["restart"] = True
        with self.assertRaisesRegex(ValueError, "restart credit"):
            audit(rows, False)

    def test_replaced_compiler_does_not_count(self):
        before = {"0": (3, 10, 30), "1": (4, 10, 30), "2": (5, 10, 30)}
        after = {"0": (3, 20, 50), "1": (6, 10, 50), "2": (5, 10, 50)}
        self.assertEqual(progress(before, after), {"2": 20})

    def test_both_compilers_must_run(self):
        for parity in (0, 1):
            rows = load(True)
            ticks = rows[5]["compiler_ticks"]
            for key in ticks:
                if int(key) % 2 == parity:
                    ticks[key] = 0
            with self.assertRaisesRegex(ValueError, "no compiler progress"):
                audit(rows, True)
