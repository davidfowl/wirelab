import unittest

from .worker import match


def sample():
    # Two verified GETs. Selection occurs exactly 100 ms after the worker
    # goes idle, before the third GET. All times are monotonic nanoseconds.
    client = dict(port=41001, sends=[10, 50, 100000100], replies=[40, 90],
                  failure=dict(index=0, number=2, failed=100000110))
    return dict(logged=True, split=False, clients=[client], events=[
        "1 0 accept 41001", "2 0 enter 0", "20 0 read 37", "30 0 idle 0",
        "60 0 read 37", "70 0 idle 0", "100000070 0 selected 70",
        "100000071 0 retire 70", "100000072 0 leave 0",
    ])


class Worker(unittest.TestCase):
    def test_terminal_recheck(self):
        trace = sample()
        expected = dict(idle=70, selected=100000070, retired=100000071, leave=100000072)
        self.assertEqual(match(trace, 0, 2), expected)
        # Neither a successful send nor an attempt proves receipt. Allow
        # attempts before selection as well as after retirement.
        trace["clients"][0]["sends"][-1] = 100
        self.assertEqual(match(trace, 0, 2), expected)

    def test_missing_identity(self):
        trace = sample()
        for index, number in ((-1, 2), (1, 2), (0, 0), (0, 1)):
            self.assertIsNone(match(trace, index, number))
        for change in (dict(split=True), dict(logged=False, events=[])):
            self.assertIsNone(match(trace | change, 0, 2))
        client = trace["clients"][0]
        client["failure"]["index"] = 1
        self.assertIsNone(match(trace, 0, 2))
        del client["failure"]
        self.assertIsNone(match(trace, 0, 2))

    def test_worker_reused(self):
        trace = sample()
        trace["events"] += ["100000080 0 accept 41002", "100000081 0 enter 0",
                            "100000082 0 leave 0"]
        self.assertEqual(match(trace, 0, 2)["leave"], 100000072)
        trace["clients"][0]["port"] = 41002
        self.assertIsNone(match(trace, 0, 2))

    def test_first_followup(self):
        trace = sample()
        trace["events"] = trace["events"][:3] + trace["events"][-4:]
        client = trace["clients"][0]
        del client["sends"][1]
        client["replies"].pop()
        client["failure"]["number"] = 1
        self.assertEqual(match(trace, 0, 1)["idle"], 70)
        del trace["events"][-3:-1]
        self.assertIsNone(match(trace, 0, 1))

    def test_positive_recheck(self):
        trace = sample()
        trace["clients"][0]["sends"][-1] = 100
        trace["events"][-2] = "100000071 0 read 1"
        self.assertIsNone(match(trace, 0, 2))
        # A later retirement belongs to the new input.
        trace["events"][-1:] = ["100000072 0 idle 0", "200000072 0 selected 100000072",
                                "200000073 0 retire 100000072", "200000074 0 leave 0"]
        self.assertIsNone(match(trace, 0, 2))

    def test_early_or_stale(self):
        for position, line in ((-3, "100000069 0 selected 70"), (-2, "100000071 0 retire 30"),
                               (4, "49 0 read 37")):
            trace = sample()
            trace["events"][position] = line
            with self.subTest(line=line), self.assertRaises(ValueError):
                match(trace, 0, 2)
