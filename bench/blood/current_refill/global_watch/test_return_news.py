"""Check report consumption after the final empty read."""
from pathlib import Path
import subprocess
import unittest

from . import model, return_news, test_storage, test_turn

HERE = Path(__file__).parent


class ReturnNews(unittest.TestCase):
    def test_schedule(self):
        model.check("safe", module="ReturnNews")
        model.check("erase", 'stage = "seat"', "consumed = 0", module="ReturnNews")
        model.check("ignore", 'stage = "seat"', "consumed = 0", module="ReturnNews")
        model.check("sticky", "bit = TRUE", "turns = 1", module="ReturnNews")
        model.check("witness", "turns = 1", "consumed = 1", module="ReturnNews")

    def test_turns(self):
        subprocess.run(["lean", "-DwarningAsError=true", HERE / "ReturnNews.lean"], check=True)

    def test_only_pre_read_clear(self):
        idle = test_storage.original("idle")
        modified = return_news.defer(idle)
        clear = "        forget_news(listener.room, place)\n"
        self.assertEqual(idle.replace(clear, "", 1), modified.replace("_place: u64,", "place: u64,", 1))
        self.assertEqual(modified.count(clear), 1)
        with self.assertRaises(ValueError):
            return_news.defer(modified)
        fn = test_turn.boundary.function
        original = test_storage.original("room")
        put = fn(original, "put_back")
        marks = ["listener.room.table.with", "table.news[place] }", "table.news[place] = false",
                 "if news && !guest.closing", "Option<Guest>.Some(move guest)", "sit(mut table, move guest)",
                 "send_job(listener, .Serve(move more))"]
        points = [put.index(s) for s in marks]
        self.assertEqual(points, sorted(points))
        self.assertIn("if news { table.news[place] = true }", fn(original, "call"))
