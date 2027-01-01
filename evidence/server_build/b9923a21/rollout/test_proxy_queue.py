"""Replay the two controlled pauses without creating sockets or signaling workers."""
import json
from pathlib import Path
from unittest import TestCase

from . import proxy_queue

HERE = Path(__file__).parent


class ProxyQueue(TestCase):
    def setUp(self):
        self.rows = json.loads((HERE / "proxy_queue.json").read_bytes())
        self.row = self.rows[1]
        self.step = self.row["step"]

    def reject(self, message):
        with self.assertRaisesRegex(ValueError, message):
            proxy_queue.validate(self.rows)

    def test_original_both_directions(self):
        self.assertEqual(proxy_queue.validate(self.rows), (HERE / "proxy_queue.trace").read_text())
        self.assertEqual([row["observer"] for row in self.rows], ["e1a4e3a778b139b210fe2654725c8b1fb67ac135"] * 2)
        self.rows.reverse()
        self.reject("direction")

    def test_same_total_different_sockets(self):
        after = self.step["after"]
        after["1"] = after.pop(next(iter(after)))
        self.reject("listener")

    def test_same_total_different_depths(self):
        after = self.step["after"]
        first, second = after
        after[first] -= 1
        after[second] += 1
        self.reject("distribution")

    def test_not_drained(self):
        empty = self.step["empty"]
        empty[next(iter(empty))] = 1
        self.reject("queue depth")

    def test_workers_resumed_before_second_observation(self):
        self.step["resumed"] = self.step["preserved"] - 1
        self.reject("order")

    def test_duplicate_reply(self):
        self.step["replies"][-1] = 0
        self.reject("reply")

    def test_repeated_upstream_id(self):
        self.row["attempts"][1] = self.row["attempts"][0]
        self.reject("identity")

    def test_old_worker(self):
        line = self.row["attempts"][0]
        self.row["attempts"][0] = self.row["workers"][0] + " " + line.split(" ", 1)[1]
        self.reject("proxy worker")

    def test_wrong_upstream(self):
        old, new = self.row["ports"]
        line = self.row["attempts"][0]
        self.row["attempts"][0] = line.replace(f":{new} ", f":{old} ")
        self.reject("route")

    def test_failed_shutdown(self):
        self.row["exits"][0] = 1
        self.reject("failed drain")
