"""Keep observed workload failures distinct from errors in their evidence."""
import unittest

from ..check import SILENT
from .capture import join
from .queue import audit_queue
from .replay import HERE, audit, check_times, controls, explain, read, series


def archive(name):
    return read(HERE / (name + ".jsonl"))


class ClockTests(unittest.TestCase):
    def test_crowded(self):
        prefix, paired, repeat = map(archive, ("single", "paired", "repeat"))
        # The first series stopped on a join error after three of four blocks.
        self.assertEqual(series(prefix, 3, [0, 1])["results"], {"pass": 12})
        with self.assertRaisesRegex(ValueError, "incomplete series"):
            series(prefix, 4, [0, 1])
        for name in ("old", "new"):
            self.assertEqual(len({r["sha256"] for r in prefix + paired + repeat if r["build"] == name}), 1)
        comparison = series(paired, 2, [0, 1, 4])
        self.assertEqual(comparison["results"], {"pass": 12})
        self.assertEqual(comparison["reasons"], {"no follow-up attempted": 1})
        self.assertEqual(series(repeat, 4, [0, 1]), dict(
            results={"pass": 11, SILENT: 5},
            reasons={"attempt after empty read": 3, "EOF before send": 5},
            limits_ns={100_000_000: 16}, rejected_by_trial=16))

        # All eight workers returned their slots before the client resumed.
        # One nominal wake time already fell after the final read began.
        after = 0
        for row in repeat:
            for peer in row["selected"]:
                idle, first, second, probe, retire, leave = peer["worker"][-6:]
                self.assertEqual((retire[0], leave[0]), ("retire", "leave"))
                self.assertTrue(idle[1] <= min(first[2], second[2]))
                pause = next(e for e in reversed(peer["client"]) if e[0] == "sleep")
                wake = next(e for e in reversed(peer["client"]) if e[0] == "wake")
                self.assertLess(leave[1], wake[1])
                after += pause[1] + pause[2] > probe[1]
        self.assertEqual(after, 1)

    def test_delivery(self):
        rows = archive("control")
        self.assertEqual(controls(rows), dict(limits_ns={100_000_000: 8}, rejected_by_trial=0))
        rows[0]["waiter_reply"] = 1
        with self.assertRaisesRegex(ValueError, "wrong waiter window"):
            controls(rows)

    def test_queue(self):
        rows = archive("queue")
        self.assertEqual(audit_queue(rows), [True, False, False, True])
        worker = rows[1]["retired"]
        worker["notice"][0] = worker["idle"][0] + 999_999_999
        with self.assertRaisesRegex(ValueError, "before the applied threshold"):
            audit_queue(rows)

    def test_wrong_evidence(self):
        row = archive("repeat")[2]
        [peer] = row["selected"]
        row["selected"] = []
        with self.assertRaisesRegex(ValueError, "missing client failure"):
            audit(row, [])
        peer["outcome"] = "noticed"
        with self.assertRaisesRegex(ValueError, "wrong client outcome"):
            explain(peer, [])
        peer["outcome"] = "lost"
        peer["worker"][-3][2] += 1
        with self.assertRaisesRegex(ValueError, "different idle interval"):
            explain(peer, [])
        del peer["worker"][-3:]
        with self.assertRaisesRegex(ValueError, "invalid final read"):
            explain(peer, [])

    def test_impossible_observations(self):
        row = archive("repeat")[2]
        row["endings"]["unrecorded"] = 0
        with self.assertRaisesRegex(ValueError, "unknown connection outcome"):
            audit(row, [])
        del row["endings"]["unrecorded"]
        row["result"]["replies"] = 0
        with self.assertRaisesRegex(ValueError, "fewer replies"):
            audit(row, [])
        peer = archive("control")[0]["selected"]
        admission = next(e[1] for e in peer["worker"] if e[0] == "admit")
        peer["client"][3][1] = admission - 1
        with self.assertRaisesRegex(ValueError, "client reply before handler"):
            explain(peer, [])
        peer = archive("control")[0]["selected"]
        peer["client"][-2][1] = peer["client"][-1][1] = peer["worker"][-3][1]
        with self.assertRaisesRegex(ValueError, "EOF before final read"):
            explain(peer, [])

    def test_last_move_boundary(self):
        mine, now = 400_000_000, 600_000_000
        self.assertEqual(check_times([(mine, now, now - 100_000_000)]), [100_000_000])
        with self.assertRaisesRegex(ValueError, "invalid selection timing"):
            check_times([(mine, now, now - 99_999_999)])

    def test_port_reuse(self):
        clients = [(17, [("connect", at), ("send", at + 1), ("lost", at + 2)]) for at in (10, 20)]
        lines = ["11 1 accept 17", "12 1 leave 0", "21 3 accept 17"]
        result = join(lines, clients)
        self.assertEqual(result["reused_ports"], 1)
        self.assertEqual([p["worker"][0][2] for p in result["selected"]], [1, 3])
        with self.assertRaisesRegex(ValueError, "ambiguous accept interval"):
            join(lines, clients[:1])
