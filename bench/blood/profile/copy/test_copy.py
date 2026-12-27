import json
from pathlib import Path
import tempfile
import unittest

from .check import HERE, check, validate
from .run import CASES_TO_RUN, MODES, SENDERS, payload, plan


class Comparison(unittest.TestCase):
    def test_balanced_order(self):
        self.assertEqual(len(list(plan())), 60)
        for case in CASES_TO_RUN:
            order = [m for _, size, n, m in plan() if size == case and n == SENDERS]
            for position in range(len(MODES)):
                self.assertCountEqual(order[position::len(MODES)], MODES)
        self.assertCountEqual([m for _, _, n, m in plan() if n == 1], ["inside", "outside"] * 5)

    def test_reverse(self):
        for i in range(1, 6):
            for case, senders in (("3 B", 4), ("64 KiB", 4), ("64 KiB", 1)):
                def order(reverse):
                    return [m for r, c, s, m in plan(reverse) if (r, c, s) == (i, case, senders)]
                self.assertEqual(order(False), order(True)[::-1])

    def test_same_payload(self):
        self.assertEqual(payload(3), b"ABC")
        self.assertEqual(payload(65536), (b"ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 2521)[:65536])

    def test_unmatched_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for filename in ("results.jsonl", "reverse.jsonl"):
                data = (HERE / filename).read_text()
                if filename == "reverse.jsonl":
                    head, rest = data.split("\n", 1)
                    data = json.dumps(json.loads(head) | {"reply": "0"*64}) + "\n" + rest
                (folder / filename).write_text(data)
            with self.assertRaisesRegex(ValueError, "binaries differ"):
                check(folder)

    def test_replay(self):
        rows, repeat = check(HERE)
        with self.assertRaises(ValueError):
            validate(repeat, False)
        for changed in (rows[:-1], [rows[1], rows[0], *rows[2:]], [*rows, rows[0]]):
            with self.assertRaises(ValueError):
                validate(changed, False)
        for change in (dict(senders=1), dict(mode="prepared"), dict(requests=1),
                       dict(processes=5), dict(run_ns=0), dict(p99_us=0)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate([rows[0] | change, *rows[1:]], False)
