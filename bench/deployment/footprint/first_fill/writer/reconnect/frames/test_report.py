import unittest

from .report import read, replay


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.frames, self.scratch = read()

    def test_observed_misses(self):
        self.assertEqual(replay(self.frames, self.scratch), [("scratch", 1, 2), ("stock", 2, 2)])

    def test_missing_last_launch(self):
        with self.assertRaises(ValueError):
            replay(self.frames, self.scratch[:-1])

    def test_changes(self):
        for name, change in (
            ("held storage hidden", lambda f, s: s[1]["waits"].update(empty=1000, positiveIdle=0)),
            ("unjustified receipt", lambda f, s: s[-1].update(checked=1999)),
            ("wrapper lost", lambda f, s: f[5]["frames"].pop(1)),
            ("size changed", lambda f, s: f[0]["frames"][1].update(Size=112)),
            ("build changed", lambda f, s: s[0].update(library="0" * 64)),
            ("no full collection", lambda f, s: s[2].update(collected=s[2]["prior"])),
            ("missing peer", lambda f, s: f[0]["after"].update(established=999)),
            ("growth missing", lambda f, s: s[7]["buffers"].update(wire=s[5]["buffers"]["wire"])),
        ):
            with self.subTest(name=name):
                frames, scratch = read()
                change(frames, scratch)
                with self.assertRaises(ValueError):
                    replay(frames, scratch)
