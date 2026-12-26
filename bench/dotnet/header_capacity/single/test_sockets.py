import csv
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from .sockets import COLUMNS, capture, report


def samples():
    for lanes in (1, 4):
        for size in (3, 65536):
            for trial in range(1, 9):
                for server in (("before", "after") if trial % 2 else ("after", "before")):
                    yield dict(lanes=lanes, body_bytes=size, trial=trial, server=server,
                               warmup=2048, requests=4096, cpu_ns=100000, allocated_bytes=409600,
                               wall_ns=200000, peak_kib=50000, p50_ns=500, p99_ns=1000)


def write(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


class SocketReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_independent_controls_and_boundaries(self):
        write(self.folder / "aa.csv", samples())
        rows = list(samples())
        for r in rows:
            if r["server"] == "after":
                # Seven increases each, but one case has only six joint increases.
                if r["trial"] != 8:
                    r.update(cpu_ns=106000, p99_ns=1050 if r["body_bytes"] == 3 else 1060)
                if r["trial"] != (8 if r["lanes"] == 1 else 7):
                    r["wall_ns"] = 212000
                r["allocated_bytes"] -= 193536
        write(self.folder / "ab.csv", rows)
        with redirect_stdout(StringIO()) as text:
            result = report(self.folder)
        self.assertEqual([r["flags"] for r in result],
                         ["—"] * 4 + ["CPU+wall", "CPU+wall, p99", "—", "p99"])
        self.assertIn("| AA | 1 | 3 | +0.00% | +0.00% | +0.00% | 0 | 0 | 0 | 0 | +0.00 | 0 |", text.getvalue())
        self.assertIn("| AB | 4 | 3 | +6.00% | +6.00% | +5.00% | 7 | 7 | 6 | 7 | +47.25 | 8 |", text.getvalue())

    def test_exact_cpu_limit_and_six_tail_increases(self):
        path = self.folder / "ab.csv"
        rows = list(samples())
        for r in rows:
            if r["server"] == "after":
                r.update(cpu_ns=105000, wall_ns=230000, p99_ns=1200 if r["trial"] <= 6 else 900)
        write(path, rows)
        for row in capture(path):
            self.assertEqual((row["flags"], row["p99"], row["p99_up"]), ("—", 20, 6))

    def test_missing_or_invalid_pairs(self):
        path = self.folder / "ab.csv"
        rows = list(samples())
        for bad in (rows[1:], rows + rows[:1], [rows[1], rows[0], *rows[2:]],
                    [r for r in rows if r["trial"] <= 6], [dict(r, warmup=1024) for r in rows],
                    [dict(r, requests=8192) for r in rows], [dict(rows[0], p99_ns=0), *rows[1:]]):
            write(path, bad)
            with self.subTest(count=len(bad)), self.assertRaises(ValueError):
                list(capture(path))


class LibraryIdentity(unittest.TestCase):
    def test_probe_and_library_mismatch(self):
        from .run import ARTIFACTS, verify_builds
        inline = {"stock": dict(driver="a" * 64, library="b" * 64),
                  "span": dict(driver="a" * 64, library="c" * 64)}
        base = {key: "b" * 64 for key in ARTIFACTS}
        builds = {"before": base, "control": base, "after": base | {"Http11.dll": "c" * 64}}
        verify_builds(inline, builds)
        for name in builds:
            for file in ARTIFACTS:
                with self.subTest(name=name, file=file), self.assertRaises(ValueError):
                    verify_builds(inline, builds | {name: builds[name] | {file: "d" * 64}})
        with self.assertRaises(ValueError):
            verify_builds(inline, {k: {} for k in builds})


class SeparateCPUs(unittest.TestCase):
    def test_order_and_masks(self):
        import json
        from .repeat import replay_load, schedule
        rows = [dict(trial=trial, comparison=label, arm=arm, lanes=4, client=[0, 2], server=[3, 4],
                     requests=4096, cpu_ns=2000, wall_ns=3000, p50_ns=10, p99_ns=50,
                     allocated_bytes=50000, peak_kib=1000)
                for trial, label, arms in schedule() for arm in arms]
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            root = Path(tmp)

            def check(sample):
                (root / "4.jsonl").write_text("".join(json.dumps(row) + "\n" for row in sample))
                return replay_load(root, 4)

            self.assertEqual(check(rows), (0, 2, 3, 4))
            for edit in (dict(server=[2, 3]), dict(client=[0], server=[2, 3, 4]),
                         dict(client=[False, 2]), dict(server=[4, 3]), dict(arm="after"),
                         dict(lanes=1), dict(p99_ns=0)):
                with self.subTest(edit=edit), self.assertRaises(ValueError):
                    check([rows[0] | edit, *rows[1:]])
            for incomplete in (rows[:-1], rows + rows[-1:]):
                with self.assertRaises(ValueError):
                    check(incomplete)
