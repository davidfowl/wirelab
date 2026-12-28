from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

from scripts.ci import controls

PLAN = '''python -u evidence/check-a.py
  python evidence/check-b.py --lines
python -u evidence/check-c.py "${1:-native}"
python -u evidence/check-a.py
python -u -m tests.library.pieces
  dotnet build tests/library/csharp -c Release
  (cd examples/blood && blood check && blood build -o hello)
(cd src/rattle && bazel build //:http11)
'''


class Controls(unittest.TestCase):
    def test_the_list_comes_from_the_plan(self):
        self.assertEqual(controls.commands(PLAN), [["evidence/check-a.py"], ["evidence/check-b.py", "--lines"],
                                                   ["evidence/check-c.py", "compat"]])

    def test_builds_leave_out_native_rattle(self):
        self.assertEqual(controls.builds(PLAN)[len(controls.FIRST):-len(controls.LAST)], ["dotnet build tests/library/csharp -c Release",
                                                 "(cd examples/blood && blood check && blood build -o hello)"])

    def test_the_rest_keeps_its_order_and_loses_nothing(self):
        plan = PLAN + """if [[ $1 == native ]]; then
  # A remark.
  export X=1
  src/server --one \\
    --two "${1:-native}"
  python -c '
    print(1)'
  for app in a b; do
    cmp $app b
  done
  unknown-tool
fi
"""
        self.assertEqual(controls.others(plan), [
            "python -u -m tests.library.pieces", "(cd src/rattle && bazel build //:http11)", 'src/server --one\n    --two "compat"',
            "python -c '\n    print(1)'", "for app in a b; do\n    cmp $app b\n  done", "unknown-tool"])

    def test_stretches_keep_the_order(self):
        with mock.patch.dict(controls.SLOW, {"b": 4}):
            self.assertEqual(controls.stretches(list("abcde"), 2), [["a", "b"], ["c", "d", "e"]])

    def test_a_command_with_a_native_build_is_left_out(self):
        rest = controls.others((controls.ROOT / "verify.sh").read_text())
        self.assertTrue(controls.absent("cmp src/rattle/bazel-bin/wire.verdict src/rattle/bazel-bin/wire"))
        self.assertIsNone(controls.absent("python -u -m tests.library.pieces"))
        self.assertEqual(set(controls.LEFT_OUT) - set(rest), set())

    def test_every_check_has_one_part(self):
        checks = [[f"evidence/check-{n}.py"] for n in range(11)]
        with mock.patch.dict(controls.SLOW, {"evidence/check-3.py": 500}):
            jobs = controls.split(checks, 4)
        self.assertEqual(sorted(sum(jobs, [])), sorted(checks))
        self.assertIn([["evidence/check-3.py"]], jobs)

    def test_a_reason_can_name_one_mode(self):
        with mock.patch.dict(controls.SKIPPED, {"evidence/check-b.py --lines": "native"}):
            self.assertEqual(controls.reason(["evidence/check-b.py", "--lines"]), "native")
            self.assertIsNone(controls.reason(["evidence/check-b.py"]))

    def test_skipped_and_slow_checks_exist(self):
        listed = controls.commands((controls.ROOT / "verify.sh").read_text())
        names = {words[0] for words in listed} | {" ".join(words) for words in listed}
        run = set(controls.others((controls.ROOT / "verify.sh").read_text())) | {" ".join(piece) for words in listed if not controls.reason(words) for piece in controls.pieces(words)}
        self.assertEqual((set(controls.SKIPPED) | set(controls.PIECES)) - names, set())
        self.assertEqual(set(controls.SLOW) - run, set())

    def test_pieces_stand_for_the_whole_check(self):
        with mock.patch.dict(controls.PIECES, {"evidence/check-b.py --lines": (["blood", ""], "Rattle")}):
            self.assertEqual(controls.pieces(["evidence/check-b.py", "--lines"]), [["evidence/check-b.py", "blood"], ["evidence/check-b.py"]])
        self.assertEqual(controls.pieces(["evidence/check-a.py"]), [["evidence/check-a.py"]])

    def test_status_and_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "log"
            self.assertEqual(controls.run(["-c", "print('x'); raise SystemExit(3)"], log)[0], 3)
            self.assertEqual(log.read_text(), "x\n")
            self.assertEqual(controls.run("false | cat", log)[0], 1)
            child = "import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']).pid, flush=True); input() if 0 else __import__('time').sleep(60)"
            with mock.patch.object(controls, "LIMIT", 1):
                self.assertIsNone(controls.run(["-c", child], log)[0])
            time.sleep(0.2)
            state = Path(f"/proc/{int(log.read_text())}/stat")
            self.assertTrue(not state.exists() or state.read_text().split()[2] == "Z")

    def test_a_failure_does_not_stop_the_rest(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(controls, "commands", return_value=[["a"], ["b"]]), \
                mock.patch.object(controls, "run", side_effect=[(1, 0), (0, 0)]) as run, \
                mock.patch.object(controls, "report") as report, \
                mock.patch.object(sys, "argv", ["controls", "--logs", folder]), mock.patch("builtins.print"):
            for name in "ab":
                (Path(folder) / f"{name}.log").write_text("")
            with self.assertRaises(SystemExit) as stop:
                controls.main()
            self.assertEqual((stop.exception.code, run.call_count), (True, 2))
            self.assertIn("1 of 2 passed.", report.call_args_list[0][0][0])


if __name__ == "__main__":
    unittest.main()
