import subprocess
import unittest

from . import replay


def first(file):
    return replay.traffic.read(replay.HERE / (file + ".jsonl"))[0]


class PhaseTests(unittest.TestCase):
    def test_archive(self):
        runs, short, histories, control = replay.review(replay.HERE)
        self.assertEqual(sum(len(r["samples"]) for r in control), 72)
        self.assertEqual((len(runs), len(short)), (8, 24))
        self.assertEqual([n for n, _ in histories], [3, 1, 8, 33, 65])
        for row in runs + short:
            self.assertEqual(sum(replay.costs(row, short=len(row["waves"]) == 5).values()),
                             row["pid_cpu_ns"])
            self.assertEqual(sum(len(w["closed"]) for w in row["waves"]),
                             (192 if row["policy"] == "current" else 20) * (len(row["waves"]) // 5))

    def test_missing_active_client(self):
        runs = replay.traffic.read(replay.HERE / "held.jsonl")
        runs[0]["samples"][0]["replies"] -= 1
        with self.assertRaisesRegex(ValueError, "occupancy workload"):
            replay.check_held(runs, {})

    def test_cpu_reversal(self):
        row = first("phases")
        row["waves"][1]["marks"]["send"][0] = 0
        with self.assertRaisesRegex(ValueError, "phase clocks"):
            replay.costs(row)

    def test_relabel_reuse_as_restoration(self):
        row = first("phases")
        for w in row["waves"]:
            if w["extra"]:
                w["marks"]["restore"][0] = w["marks"]["reuse"][0]
        with self.assertRaisesRegex(ValueError, "CPU exceeds"):
            replay.costs(row)

    def test_swapped_order(self):
        row = first("phases")
        row["restore_first"] = not row["restore_first"]
        with self.assertRaisesRegex(ValueError, "phase clocks"):
            replay.costs(row)

    def test_wrong_owner(self):
        row = first("order")
        owners = row["owners"]
        owners[0], owners[1] = owners[1], owners[0]
        with self.assertRaisesRegex(ValueError, "retirement order"):
            replay.history(row, 16, 3)

    def test_wrong_replacement(self):
        row = first("order")
        row["events"][1][1] = row["events"][3][1]
        with self.assertRaisesRegex(ValueError, "slot mismatch"):
            replay.history(row, 16, 3)

    def test_identical_counts_and_slots_different_sequence(self):
        row = first("order")
        # Exchange just the labels and slots of events 2 and 3. Clocks,
        # clients, slot mapping and admission totals are unchanged.
        a, b = row["events"][1:3]
        a[:2], b[:2] = b[:2], a[:2]
        history = replay.history(row, 16, 3)
        self.assertEqual(history, (3, "RRAARA"))
        with self.assertRaises(subprocess.CalledProcessError) as error:
            replay.lean([history])
        self.assertIn(b"invalid refill order", error.exception.stderr)
