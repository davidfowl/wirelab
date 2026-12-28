"""Keep the current listener changes and check both aggregate allowances."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import armed_reuse, build, coincident, current_main as port, cutoff, full, skew
from . import test_armed_move_native, test_storage, vacancy_gate as gate

HERE = Path(__file__).parent
STORE = "5ed2800357a02a995bb41a406d0a78df01e89aa9f92c9fccb24c30548f946a79"
FIXED = "7fe850629529fc03d2b0a8ea0896ea2b240999af6e3ea98b13eb0159e3bceffa"


def compiler_input(store):
    class Captured(Exception):
        pass

    def run(args, **kwargs):
        if args[0] == "tar":
            return subprocess.run(args, **kwargs)
        if args[0] != "blood":
            raise AssertionError("unexpected tool")
        app = kwargs["cwd"]
        root = app.parents[2] if store else app.parents[1]
        src = root / "src/blood"
        raise Captured((app / "main.blood").read_text(), {p.name: p.read_bytes() for p in src.glob("*.blood")})

    with patch.object(build, "subprocess", wraps=subprocess) as proc:
        proc.run.side_effect = run
        try:
            port.compile_host(Path("unused"), store, fixed=True)
        except Captured as capture:
            return capture.args
    raise AssertionError("missing compiler call")


class CurrentSources(unittest.TestCase):
    def test_inputs(self):
        prior = test_armed_move_native.emitted()
        main = port.git("show", port.MAIN + ":src/blood/room.blood").decode()
        # No older pending accounting may replace #396 on the way to the compiler.
        def accounting(text):
            return text[text.index("priv fn may_wait("):text.index("\n}", text.index("priv fn oldest_reply(")) + 2]

        expected = build.change(prior, accounting(prior), accounting(main))
        for store in (False, True):
            app, src = compiler_input(store)
            self.assertEqual(src["room.blood"].decode(), expected)
            for name in ("listener.blood", "application.blood", "shutdown.blood"):
                self.assertEqual(src[name], port.git("show", port.MAIN + ":src/blood/" + name))
            self.assertEqual(app.count("max_pending_response_bytes: .Some(pending)"), 1)
            self.assertEqual(app.count("wire.RequestBodyBudget.new(134217728)"), 1)
            for n in (1, 2, 4):
                for i in range(n):
                    fd = "abc"[i] if i < n - 1 else f"fds[{i}]"
                    seats = "capacity" if n == 1 else f"capacity / {n}"
                    self.assertIn(f"host(group, {i}, pending, {fd}, {8//n}, {seats}, app, budget)", app)

    def test_target(self):
        app, _ = compiler_input(False)
        line, = [line for line in app.splitlines() if "let pending =" in line]
        code = """test "target" {
    let fds: Vec<u32> = []
    for i in 0..4 {
        fds.push(3)
        if i == 2 { continue }
""" + line + """
        assert pending * fds.len() == 134217728
    }
}"""
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        status, log = test_storage.native(build.change(code, " / fds.len()", ""))
        self.assertEqual(status, 1, log)
        self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:target\b")


CONTROL = ([0, 1, 2, 3, 7, 10, 11], [0, 1, 3, 10, 11])
TARGET = (list(range(12)), [0, 3, 5, 6, 7, 8, 9, 10, 11])


class CurrentRuns(unittest.TestCase):
    def test_store(self):
        for name, pin in (("current-main", STORE), ("fixed-main", FIXED)):
            with redirect_stdout(StringIO()):
                with (HERE / f"{name}-full.jsonl").open() as stream:
                    self.assertEqual(full.replay(stream, pin, False), 0)
                with (HERE / f"{name}-skew.jsonl").open() as stream:
                    self.assertEqual(skew.replay(stream, pin), 0)

    def test_reuse(self):
        with redirect_stdout(StringIO()):
            path = HERE / "fixed-main-reuse.jsonl"
            self.assertEqual(armed_reuse.replay(path, policy="fixed"), 0)
            with self.assertRaises(ValueError):
                armed_reuse.replay(path)

    def test_waiters(self):
        from .test_eight_split import judge
        for stem, pin, failures in (("current-main", gate.CURRENT_MAIN, CONTROL),
                                    ("fixed-main", gate.FIXED_MAIN, TARGET)):
            observed = []
            for reverse, suffix in enumerate(("", "-reverse")):
                path = HERE / f"{stem}-split{suffix}.jsonl.gz"
                with redirect_stdout(StringIO()):
                    self.assertEqual(gate.dispatch.replay(path, reverse, gate.public.pins(pin)), 1)
                with gzip.open(path) as stream:
                    rows = list(map(json.loads, stream))
                self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], failures[reverse])
                samples = [cutoff.inspect(r) for r in rows if "trace" in r]
                cutoff.cross_check(samples)
                observed.extend(rows)
            judge(self, observed, count=12)
            waves = [coincident.analyze(stem, row) for row in observed if "trace" in row]
            coincident.cross_check(waves)
            expected = (12, 5, 4, 0, 0, 0) if pin == gate.CURRENT_MAIN else (12, 12, 11, 5, 1, 0)
            self.assertEqual(coincident.totals(waves), expected)
