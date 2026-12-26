import json
from pathlib import Path
import unittest

from .build import repeat
from .report import CLIENT, metrics, read


class Checks(unittest.TestCase):
    captures = Path(__file__).with_name("windows.jsonl").read_text().splitlines()

    def test_rounds(self):
        rows = read(self.captures)
        self.assertEqual(len(rows), 54)
        for label in ("one", "four", "repeat"):
            launches = [json.loads(line) for line in self.captures if json.loads(line)["label"] == label]
            self.assertCountEqual([item["position"] for item in launches], [1, 1, 2, 2, 3, 3])
            self.assertEqual({item["senders"] for item in launches}, {1 if label == "one" else 4})
        self.assertEqual(sum(row["requests"] for row in rows.values()), 1_080_000)

    def test_client_control(self):
        lines = Path(__file__).with_name("client.jsonl").read_text().splitlines()
        self.assertEqual(len(read(lines, CLIENT)), 54)
        for line in lines:
            launch = json.loads(line)
            self.assertEqual(launch["senders"], 4)
            self.assertEqual(launch["gomaxprocs"], 1 if launch["label"] == "p1" else 2)
        with self.assertRaises(ValueError):
            read(lines)
        with self.assertRaises(ValueError):
            read(self.captures, CLIENT)
        launch = json.loads(lines[0])
        launch["gomaxprocs"] = 2
        with self.assertRaises(ValueError):
            read([json.dumps(launch), *lines[1:]], CLIENT)

    def test_missing_role_is_not_zero(self):
        launch = json.loads(self.captures[0])
        server = launch["rows"][0]["server"]
        server["residual_ns"] += server["groups_ns"].pop("pool")
        del server["wait_ns"]["pool"], server["slices"]["pool"]
        with self.assertRaisesRegex(ValueError, "missing server roles"):
            read([json.dumps(launch), *self.captures[1:]])

    def test_calibration(self):
        data = json.loads(Path(__file__).with_name("calibration.json").read_text())
        solo, pair = data["solo"], data["pair"]
        baseline = solo["tasks"][0]["wait_ns"] / solo["wall_ns"]
        self.assertTrue(data["passed"])
        self.assertEqual(len(pair["tasks"]), 2)
        for task in pair["tasks"]:
            self.assertGreater(task["slices"], 0)
            self.assertGreaterEqual(task["wait_ns"] / pair["wall_ns"], baseline + .10)

    def test_non_interchangeable(self):
        lines = self.captures
        for bad in (lines[:-1], lines + lines[:1], [lines[1], lines[0], *lines[2:]]):
            with self.assertRaises(ValueError):
                read(bad)

    def test_observations(self):
        for path, bad in (("sweep", 999), ("senders", True), ("rows.1.window", 1), ("rows.1.reconnects", 1),
                          ("rows.0.p99_us", float("nan")), ("rows.2.requests", 19999), ("rows.0.throttles", -1),
                          ("rows.2.client.residual_ns", 10**16), ("rows.0.server.slices", {}),
                          ("rows.1.server.wait_ns.pool", -1), ("rows.2.client.groups_ns.unknown", 1)):
            launch = json.loads(self.captures[0])
            target = launch
            *parts, field = path.split(".")
            for key in parts:
                target = target[int(key) if key.isdigit() else key]
            target[field] = bad
            with self.subTest(path=path), self.assertRaises(ValueError):
                read([json.dumps(launch), *self.captures[1:]])

    def test_separate_clocks(self):
        row = json.loads(self.captures[0])["rows"][0]
        row["client"].update(cpu_ns=60_000_000, wait_ns={"other": 120_000_000})
        row["server"].update(cpu_ns=100_000_000, wait_ns={"pool": 20_000_000, "sockets": 120_000_000})
        m = metrics(row)
        self.assertEqual((m["cpu"], m["wait"], m["pool_wait"], m["socket_wait"]), (5, 7, 1, 6))
        self.assertEqual((m["client_cpu"], m["client_wait"]), (3, 6))

    def test_client_boundaries(self):
        for source in ("", "dials.Store(0)", "dials.Store(0)\ndials.Store(0)\n    // Each peer appears once."):
            with self.assertRaises(ValueError):
                repeat(source)
