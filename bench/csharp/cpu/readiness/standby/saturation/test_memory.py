import json
import lzma
from pathlib import Path
import unittest

from .memory import check


def archive(mode):
    with lzma.open(Path(__file__).with_name(mode + ".json.xz"), "rt") as stream:
        return json.load(stream)


class Lifetime(unittest.TestCase):
    def test_full_runs(self):
        for mode in ("natural", "forced", "external"):
            with self.subTest(mode=mode):
                self.assertEqual(mode, check(archive(mode))["mode"])

    def test_missing_or_repeated_wave(self):
        for repeat in (False, True):
            capture = archive("natural")
            waves = capture["waves"]
            if repeat:
                waves[1] = json.loads(json.dumps(waves[0]))
            else:
                waves.pop()
            with self.subTest(repeat=repeat), self.assertRaises(ValueError):
                check(capture)

    def test_no_implicit_collection(self):
        capture = archive("forced")
        first = capture["waves"][0]
        first["forced"] = first["quiet"].copy()
        with self.assertRaisesRegex(ValueError, "full collections"):
            check(capture)
        capture = archive("natural")
        capture["mode"] = "forced"
        with self.assertRaisesRegex(ValueError, "phases"):
            check(capture)

    def test_impossible_observer_cost(self):
        capture = archive("external")
        wave = capture["waves"][0]
        wave["observer"] = wave["closed"]["allocated"]
        with self.assertRaisesRegex(ValueError, "process delta"):
            check(capture)

    def test_accounting(self):
        for key in ("methods", "Pss_Anon", "allocated"):
            capture = archive("natural")
            capture["disposed"][key] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(capture)

    def test_shortened_window(self):
        capture = archive("natural")
        capture["waves"][0]["trial"]["batches"][0]["release"] = 499_999_999
        with self.assertRaisesRegex(ValueError, "early release"):
            check(capture)
