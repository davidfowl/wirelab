"""The application, TCP client and supervisor make different observations."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from .record import Recorder
from .replay import classify, inspect, read, summary


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.process = dict(who="o", start=1, stop=10, end=20, posts=[1])
        self.data = dict(clients=2, processes=[self.process],
                         connections=[[0, 2, 3, "o"], [1, 4, 5, "o"]],
                         attempts=[[1, 6, 8, "o"], [2, 7, 11, None]])

    def test_equal_totals_wrong_identity(self):
        self.assertEqual(classify(self.data), ["answered", "before stop"])
        self.process["posts"] = [2]
        with self.assertRaisesRegex(ValueError, "reply without matching effect"):
            classify(self.data)

    def test_different_outcomes_behind_two_eofs(self):
        self.data["attempts"][0][-1] = None
        self.assertEqual(classify(self.data), ["effect without reply", "before stop"])
        self.process["posts"] = [2]
        self.assertEqual(classify(self.data), ["before stop", "effect without reply"])

    def test_same_build_after_rollback(self):
        self.data["processes"].extend([dict(who="n", start=21, stop=25, end=30, posts=[]),
                                       dict(who="o", start=31, stop=40, end=50, posts=[1])])
        with self.assertRaisesRegex(ValueError, "duplicate application effect"):
            classify(self.data)
        self.process["posts"] = []
        with self.assertRaisesRegex(ValueError, "wrong process"):
            classify(self.data)
        self.data["processes"][-1]["posts"] = []
        self.process["posts"] = [1]
        self.data["attempts"][1] = [2, 34, 37, None]
        self.assertEqual(classify(self.data), ["answered", "after exit observed"])

    def test_fresh_post_has_no_inferred_owner(self):
        self.data["connections"][1][2:] = None, None
        self.assertEqual(classify(self.data)[1], "fresh without reply")
        self.process["posts"].append(2)
        self.assertEqual(classify(self.data)[1], "effect without reply")
        self.data["attempts"].append([2, 12, 19, None])
        with self.assertRaisesRegex(ValueError, "after lost reply"):
            classify(self.data)

    def test_first_post(self):
        self.data["connections"][0][2] = 8
        self.data["attempts"][1][1] = 10
        self.assertEqual(classify(self.data), ["answered", "during stop"])

    def test_impossible_first_reply(self):
        self.data["connections"][0][2] = 9
        with self.assertRaisesRegex(ValueError, "first POST"):
            classify(self.data)

    def test_missing_report(self):
        recorder = Recorder()
        recorder.start("o")
        recorder.stop()
        with self.assertRaisesRegex(ValueError, "incomplete application report"):
            recorder.report("o", ["Posts", "2", "1"])

    def test_missing_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "incomplete.jsonl"
            path.write_text('["attempts",2,[2,7,11,null]]\n')
            with self.assertRaisesRegex(ValueError, "missing or repeated"):
                read(path)


SAMPLES = Path(__file__).with_name("samples")


class ArchiveTests(unittest.TestCase):
    def test_reports(self):
        # Attempts, answered, no record before/during/after stop, lost fresh GETs.
        expected = {
            "blood": (3212, 3115, 3, 63, 31, [73, 386, 387, 388]),
            "blood-repeat": (4763, 4658, 0, 82, 23, []),
            "rattle": (3969, 3879, 0, 67, 23, [386]),
            "rattle-repeat": (4576, 4486, 0, 61, 29, []),
            "csharp": (2200, 2102, 22, 52, 24, []),
            "csharp-repeat": (4768, 4672, 0, 63, 33, [121, 436]),
        }
        self.assertEqual(set(expected), {p.stem for p in SAMPLES.glob("*.jsonl")})
        for name, (total, answered, before, during, after, lost) in expected.items():
            with self.subTest(run=name), redirect_stdout(StringIO()):
                data = read(SAMPLES / (name + ".jsonl"))
                self.assertEqual(data["swaps"], 20)
                self.assertEqual(len(data["attempts"]), total)
                results, fresh = inspect(data)
                counts = Counter(results)
                self.assertEqual([counts[k] for k in ("answered", "before stop", "during stop",
                                                      "after exit observed")], [answered, before, during, after])
                self.assertEqual(counts["effect without reply"], 0)
                self.assertEqual(fresh, len(lost))
                self.assertEqual([i for i, c in enumerate(data["connections"], 1) if c[2] is None], lost)
                self.assertFalse(any(a[0] in lost for a in data["attempts"]))
                if lost:
                    with self.assertRaisesRegex(ValueError, "unanswered first request"):
                        summary(data)
                else:
                    summary(data)

    def test_lost_reply_survives_aggregate_failure(self):
        data = read(SAMPLES / "csharp.jsonl")
        # Turn one last successful POST on a reused socket into an EOF.
        last = {a[0]: i for i, a in enumerate(data["attempts"], 1)}
        number, attempt = next((i, a) for i, a in enumerate(data["attempts"], 1)
                               if a[-1] and last[a[0]] == i and data["connections"][a[0] - 1][2] < a[1])
        version = "old" if attempt[-1] == "o" else "new"
        attempt[-1] = None
        final = data["rows"][-1]
        final["post_unanswered"] += 1
        final[version + "_replies"] -= 1
        data["missed"].append("handler mismatch")
        output = StringIO()
        with redirect_stdout(output), self.assertRaisesRegex(ValueError, "original rollout"):
            summary(data)
        self.assertIn(f"Recorded without a reply [{number}]", output.getvalue())

    def test_truncated_run(self):
        data = read(SAMPLES / "csharp.jsonl")
        data["processes"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete swaps"):
            inspect(data)
