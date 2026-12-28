from copy import deepcopy
from unittest import TestCase

from . import report as replay


class Replay(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = replay.first.read(replay.HERE / "trials.jsonl")
        _, cls.probes = replay.first.read(replay.HERE / "probe.jsonl")

    def test_measurements(self):
        rows, probes = replay.read(replay.HERE)
        self.assertEqual(sum(r["checked"] for r in rows), 4_608_000)
        self.assertEqual(sum(r["checked"] for r in probes), 768_000)
        for r in rows + probes:
            self.assertEqual(replay.progress(r), sum(v[4] < 1000 for v in r["progress"]))

    def test_controls(self):
        for name, mutate in (
            ("short", lambda data: data.pop()),
            ("no repeat", lambda data: data[2].update(server="stock")),
            ("wrong library", lambda data: data[1].update(binary=data[0]["binary"])),
            ("wrong payload", lambda data: data[2].update(body_bytes=3)),
            ("wrong budget", lambda data: data[1].update(settings={})),
            ("wrong period", lambda data: data[0].update(interval_ns=50_000_001)),
            ("missing CPU", lambda data: data[0].update(client_cpu_ns=0)),
            ("lost wave", lambda data: data[0]["progress"].pop()),
            ("missing peer", lambda data: data[0].update(end_peers=999)),
            ("wrong worker count", lambda data: data[3].update(processes=4)),
            ("new driver CPU", lambda data: data[0].update(driver_cpus=[2])),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                data = deepcopy(self.rows)
                mutate(data)
                replay.validate(self.pins, data, False)

    def test_probe_setting(self):
        probes = deepcopy(self.probes)
        probes[1]["config"]["GCGen0MaxBudget"] = "209715200"
        with self.assertRaisesRegex(ValueError, "Gen0 budget"):
            replay.validate(self.pins, probes, True)

    def test_partition(self):
        row = deepcopy(self.rows[0])
        i = next(j for j, v in enumerate(row["progress"]) if v[4] == 1000)
        for counts in ([0, 0, 0, 0, 999, 0], [1000, 0, 0, 0, 0, 0], [0, 0, 0, 1, 999, 0],
                       [0, 0, 0, 0, 1000, 1]):
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                row["progress"][i] = counts
                replay.progress(row)

    def test_per_socket_lanes(self):
        span = replay.run.INTERVAL_NS + 1
        # At a late wave, two unstarted requests can share a sender only
        # if a sender handles more than one socket.
        late = [0, 2, 0, 0, 998, 1]
        self.assertEqual(replay.partition(late, 0, span, 1, 4), 998)
        with self.assertRaisesRegex(ValueError, "sender progress"):
            replay.partition(late, 0, span, 1, 1000)
        with self.assertRaisesRegex(ValueError, "sender progress"):
            replay.partition([0, 0, 5, 0, 995, 0], 0, span, 1, 4)

    def test_strict_deadline_mutant(self):
        def too_early(d, gate, start, sent, end):
            return replay.run.bucket(d - 1, gate, start, sent, end)
        with self.assertRaisesRegex(ValueError, "Lean deadline partition"):
            replay.lean_buckets(too_early)
