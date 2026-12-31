import unittest

from .replay import EVIDENCE, TRACE, check, marks, records


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = records()
        self.first = self.rows[0]

    def test_recorded_marks(self):
        self.assertEqual(marks(self.rows), TRACE.read_text())

    def test_rc6_in_both_directions(self):
        old, candidate = "b0365fd0", "1b9c934e"
        for name, outgoing, incoming in (("into-rc6", old, candidate), ("out-of-rc6", candidate, old)):
            with self.subTest(direction=name):
                rows = records(EVIDENCE / candidate / "drain" / (name + ".jsonl"))
                builds = dict(current=outgoing, previous=incoming)
                self.assertEqual(marks(rows, builds), TRACE.read_text())
                with self.assertRaisesRegex(ValueError, "wrong adapter"):
                    marks(rows, dict(current=incoming, previous=outgoing))

    def test_missing_replacement_sample(self):
        del self.first["overlap"]["previous"]["rssKiB"]
        with self.assertRaisesRegex(ValueError, "overlap"):
            check(self.first)

    def test_first_writer_cannot_finish_before_second_reader_resumes(self):
        second, first = self.first["writers"]
        first["eofMs"] = second["eofMs"] - 1
        with self.assertRaisesRegex(ValueError, "out of order"):
            check(self.first)

    def test_short_reply_with_successful_producer(self):
        self.first["writers"][0]["bytes"] -= 1
        with self.assertRaisesRegex(ValueError, "writer"):
            check(self.first)

    def test_complete_reply_with_failed_producer(self):
        self.first["writers"][1]["host"] = "interrupted 1"
        with self.assertRaisesRegex(ValueError, "writer"):
            check(self.first)

    def test_queue_was_already_empty_at_rebind(self):
        self.first["afterGetQueued"][0] = 0
        with self.assertRaisesRegex(ValueError, "blocked"):
            check(self.first)

    def test_replacement_cold_start_counts(self):
        self.first["stopMs"] = 6001
        with self.assertRaisesRegex(ValueError, "budget"):
            check(self.first)

    def test_wrong_library(self):
        self.first["current"]["Http11.dll"] = self.first["previous"]["Http11.dll"]
        with self.assertRaisesRegex(ValueError, "adapter"):
            check(self.first)

    def test_missing_pair(self):
        with self.assertRaises(ValueError):
            marks(self.rows[:-1])
