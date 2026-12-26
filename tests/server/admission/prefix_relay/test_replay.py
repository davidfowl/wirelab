import json
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .run import load, validate

HERE = Path(__file__).resolve().parent


class Trace(unittest.TestCase):
    def get(self, mode, language="csharp"):
        artifact = json.loads((HERE / "current" / (language + ".json")).read_text())
        row, = (r for r in artifact["runs"] if r["mode"] == mode)
        validate(row, language)
        return row

    def test_wire(self):
        for mode, key in (("hold", "fresh"), ("forward", "upstream"), ("forward", "same")):
            row = self.get(mode)
            event, = (e for e in row["events"] if e[0] == key)
            event[2] = event[2][2:]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "request bytes"):
                validate(row, "csharp")

    def test_early_close(self):
        for language in ("csharp", "blood", "rattle"):
            row = self.get("hold", language)
            times = {e[0]: e for e in row["events"]}
            times["retired"][1] = times["waiter_sent"][1]
            with self.assertRaisesRegex(ValueError, "early EOF"):
                validate(row, language)

    def test_missing_settle(self):
        row = self.get("forward")
        times = {e[0]: e for e in row["events"]}
        times["quiet"][1] = times["waiter_sent"][1]
        with self.assertRaisesRegex(ValueError, "short silence"):
            validate(row, "csharp")

    def test_duplicate(self):
        row = self.get("forward")
        i = next(i for i, e in enumerate(row["events"]) if e[0] == "same")
        row["events"].insert(i, row["events"][i])
        with self.assertRaisesRegex(ValueError, "wrong events"):
            validate(row, "csharp")

    def test_distinct_second(self):
        row = self.get("hold")
        events = {e[0]: e for e in row["events"]}
        events["second"][2] = events["admitted"][2]
        with self.assertRaises(AssertionError):
            validate(row, "csharp")

    def test_no_second_on_stale(self):
        row = self.get("stale")
        row["events"][-3][0] = "second"
        with self.assertRaisesRegex(ValueError, "no stale failure"):
            validate(row, "csharp")

    def test_exact_tick(self):
        row = self.get("hold")
        events = {e[0]: e for e in row["events"]}
        events["retired"][1] = events["upstream"][1] + 99_000_000
        with self.assertRaisesRegex(ValueError, "early EOF"):
            validate(row, "csharp")
        events["retired"][1] += 1
        validate(row, "csharp")

    def test_reply_lines(self):
        row = self.get("hold")
        first, = (e for e in row["events"] if e[0] == "first")
        first[2] = first[2].replace("0d0a", "0a")
        with self.assertRaisesRegex(ValueError, "wrong head boundaries"):
            validate(row, "csharp")

    def test_waiter_observation(self):
        for language in ("blood", "rattle", "csharp"):
            row = self.get("forward", language)
            t = {key: stamp for key, stamp, _ in row["events"]}
            receipt = row["receipt"]
            # An early waiter reply can be hidden by a late client read.
            # Keep the original client timestamps and alter readiness only.
            started = receipt["started"]
            receipt["started"] = t["same"]
            with self.assertRaisesRegex(ValueError, "started after quiet window"):
                validate(row, language)
            receipt["started"] = started
            receipt["readable"] = t["same"] - 1
            with self.assertRaisesRegex(ValueError, "readable before suffix"):
                validate(row, language)
            receipt["readable"] = t["same"]
            validate(row, language)
            receipt["eof"] = t["admitted"] - 1
            with self.assertRaisesRegex(ValueError, "waiter clock order"):
                validate(row, language)

    def test_missed_idle_limit(self):
        row = self.get("hold", "rattle")
        times = {key: t for key, t, _ in row["events"]}
        delay = 1_000_000_000 - (times["admitted"] - times["queued"])
        for event in row["events"]:
            if event[1] >= times["admitted"]:
                event[1] += delay
        row["receipt"]["eof"] += delay
        with self.assertRaisesRegex(ValueError, "idle admission missed"):
            validate(row, "rattle")

    def test_archives(self):
        for path in (HERE / "blood.json", HERE / "csharp.json"):
            load(path)
        for series in ("current", "independent"):
            for name in ("csharp", "blood", "rattle"):
                load(HERE / series / (name + ".json"))

    def test_build_identity(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "rattle.json"

            def reject(artifact, reason):
                path.write_text(json.dumps(artifact))
                with self.assertRaisesRegex(ValueError, reason):
                    load(path)

            # The two eight-slot servers have the same pin count.
            blood = load(HERE / "current/blood.json")
            reject(blood, "trace language")
            blood["language"] = "rattle"
            reject(blood, "build records")
            del blood["builds"]
            reject(blood, "build records")
            native = load(HERE / "current/rattle.json")
            native["builds"]["src/rattle/bazel-bin/hello.verdict"] = "0" * 64
            reject(native, "native verdict")
            native = load(HERE / "current/rattle.json")
            path.write_text(json.dumps(native))
            with patch(__package__ + ".run.build_ids", return_value={}):
                with self.assertRaisesRegex(ValueError, "different local build"):
                    load(path, check_builds=True)
            native["runs"].pop()
            reject(native, "wrong modes")
