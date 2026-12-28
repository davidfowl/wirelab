"""Keep the limits independent of how many closures Vigil sees."""
from unittest import TestCase
from unittest.mock import patch

from . import replay


class Recordings(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.predictions = replay.original.projection()

    def reject(self, change):
        rows = list(replay.recorded(replay.HERE, "forward"))
        change(rows)
        with patch.object(replay.original, "projection", return_value=self.predictions), \
             patch.object(replay, "recorded", side_effect=[rows]), \
             self.assertRaises(ValueError):
            list(replay.audit(replay.HERE))

    def test_wrong_owner(self):
        self.reject(lambda rows: rows[22]["closed"].__setitem__(0, 1))

    def test_exactly_one_second(self):
        def late(rows):
            stamp = rows[22]["stamps"][0]
            stamp[2] = stamp[0] + 1_000_000_000
        self.reject(late)

    def test_missed_return(self):
        self.reject(lambda rows: rows[28].update(reused=7))

    def test_silent_close(self):
        self.reject(lambda rows: rows[-1]["rows"][0]["observed"].update(noticed=1))

    def test_mixed_build(self):
        self.reject(lambda rows: rows[22].update(sha256=replay.PINS["veto"]))

    def test_marks(self):
        lines = list(replay.audit(replay.HERE))
        self.assertEqual(lines.count("  expect holds"), 8)
        self.assertEqual(lines.count("  expect violates one_displaced"), 4)
