"""Check the worker probe's socket lifetime alongside the native controls."""
import unittest

from . import model, test_storage, test_turn, worker_pressure


class WorkerModel(unittest.TestCase):
    def test_rival_return(self):
        model.check("safe", module="WorkerProbe")
        model.check("early", "unsafe = TRUE", "socket = FALSE", module="WorkerProbe")
        model.check("absent", "opened = TRUE", "socket = FALSE", module="WorkerProbe")
        model.check("leak", "opened = TRUE", "socket = FALSE", module="WorkerProbe")
        model.check("witness", "pending = {}", "socket = FALSE", module="WorkerProbe")

    def test_nesting(self):
        src = worker_pressure.room(test_storage.original("room"))
        fn = test_turn.boundary.function
        for name in ("worker_waiting", "hand_back"):
            code = fn(src, name)
            self.assertLess(code.index("listener.socket.with"), code.index("listener.worker_probe.with"))
            self.assertNotIn("room.table.with", code)
        probe = fn(src, "sample_worker")
        self.assertLess(probe.index("probe.reports.clear()"), probe.index("std.sys.Poll.wait("))
        self.assertNotIn(".Edge", probe)
        body = fn(src, "hand_back")
        self.assertLess(body.index("release_worker_probe"), body.index("std.mem.replace"))
        hand = fn(worker_pressure.idle(test_storage.original("idle")), "hand_over")
        self.assertLess(hand.index("worker_waiting("), hand.index("allow_claim("))
