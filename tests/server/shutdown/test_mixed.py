"""Replay the two native builds and challenge the mixed-writer diagnostic."""
from collections import Counter
import itertools
import json
from pathlib import Path
import shutil
import subprocess
from unittest import TestCase, skipUnless

from tests.server.shutdown import mixed

ROOT = Path(__file__).resolve().parents[3]
BUILDS = ("3e6c70ff0bf7908609fd3a4ae6a4d62588f2adb4613306ad18d0481b6432111a",
          "4c64fcca0a3ee320b530cee69dd1b3edfec722d0d3abb255fbbfcb29102f2cf7")


def archive():
    for path in sorted(Path(__file__).with_name("results").joinpath("mixed").glob("*.jsonl")):
        yield from map(json.loads, path.read_text().splitlines())


class Trace(TestCase):
    peers = {"11": 1, "33": 2, "22": 3}
    listener = "11 0.000000000 shutdown(4<TCP:[10]>, SHUT_RD) = 0"
    first = "12 0.990000000 shutdown(7<TCP:[11]>, SHUT_RDWR) = 0"
    target = "12 0.010000001 shutdown(8<TCP:[33]>, SHUT_RDWR) = 0"

    def test_match_the_short_socket_even_when_the_first_interval_is_too_small(self):
        events = mixed.timeline([
            self.listener, self.first, self.target,
            "14 0.000000001 shutdown(5<TCP:[22]>, SHUT_WR <unfinished ...>",
            "13 0.000000002 shutdown(6<TCP:[11]>, SHUT_WR) = 0",
            "14 0.000000003 <... shutdown resumed>) = 0",
            "15 0.000000004 shutdown(9<TCP:[33]>, SHUT_WR) = 0",
            "11 0.000000005 shutdown(4<TCP:[44]>, SHUT_RD) = 0",
        ], self.peers)
        self.assertEqual(mixed.check_events(events, {"passed": False, "writer": 2}, {"2": [[10_000_000]]}), 1_000_000_001)
        with self.assertRaises(ValueError):
            mixed.check_events(events, {"passed": True}, {"2": [[10_000_000]]})

    def test_listener_only_cannot_confirm_a_pass(self):
        events = mixed.timeline([self.listener], self.peers)
        with self.assertRaises(ValueError):
            mixed.check_events(events, {"passed": True}, {"2": [[10_000_000]]})

    def test_duplicate_and_impossible_interruption(self):
        calls = [[0, 0, "RD"], [1, 2, "WR"], [2, 3, "WR"],
                 [990_000_000, 1, "RDWR"], [10**9, 1, "WR"]]
        row = {"passed": True}
        mixed.check_events(calls, row, {"2": [[10_000_000]]})
        with self.assertRaisesRegex(ValueError, "too early"):
            mixed.check_events(calls, row, {"2": [[9_999_999]]})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            mixed.check_events(calls + [[10**9, 1, "RDWR"]], row, {"2": [[10_000_000]]})

    def test_unmatched_failed_and_incomplete_calls(self):
        for bad in (self.first.replace("[11]", "[99]"), self.first.replace("RDWR", "RD"),
                    self.first.replace("= 0", "= -1"), self.first.replace(") = 0", " <unfinished ...>")):
            with self.subTest(line=bad), self.assertRaises(ValueError):
                mixed.timeline([self.listener, bad], self.peers)

    def test_a_later_interrupt_cannot_explain_an_already_closed_writer(self):
        with self.assertRaises(ValueError):
            mixed.interruption([[5, 2, "WR"], [9, 2, "RDWR"]], 2)

    def test_post_expiry_delay_is_not_charged_to_grace(self):
        self.assertEqual(mixed.queued_during_grace({"2": [[0, 0, 0], [1_400_000_000, 0, 400_000_000]]}), 0)


class Recorded(TestCase):
    def test_profiles_and_observations(self):
        profiles, failed = Counter(), Counter()
        for row in archive():
            p = row["portable"]
            profiles[row["sha256"], row["nice"], row["competing"], "events" in row] += 1
            self.assertNotIn("trace_error", row)
            self.assertEqual(p["id"], "shutdown.mixed.expire")
            if "events" in row:
                self.assertEqual(mixed.check_events(row["events"], p, row["reader_ns"]), row.get("interrupt_ns"))
            if p["passed"]:
                self.assertTrue(p["restart"])
                self.assertEqual(p["bodyBytes"][1:], [2**24, 2**24])
                self.assertTrue(0 < p["bodyBytes"][0] < 2**24)
                self.assertLess(max(p["reader_eof_ms"][1:]), 1000)
                continue
            self.assertTrue(row["competing"] and row["nice"] > 0)
            failed[p.get("writer")] += 1
            if "writer" not in p:
                self.assertTrue(p["error"].startswith("inconclusive: observer resumed"))
                self.assertFalse(row["reader_ns"])
                continue
            self.assertEqual(p["expected_bytes"], 2**24)
            self.assertEqual(p["grace_ms"], 1000)
            self.assertTrue(0 < p["received_bytes"] < p["expected_bytes"])
            if "events" in row:
                self.assertGreaterEqual(row["interrupt_ns"], 10**9)
                self.assertGreater(mixed.queued_during_grace(row["reader_ns"]), 782_000_000)
        flags = (False, True)
        self.assertEqual(profiles, {key: 2 for key in itertools.product(BUILDS, (0, 16, 19), flags, flags)})
        self.assertEqual(failed, {2: 11, 3: 4, None: 1})

    @skipUnless(shutil.which("lean"), "Lean 4 required for the counter bound")
    def test_lean_agrees_with_reader_accounting(self):
        source = (ROOT / "lean/ReaderProgress.lean").read_text()
        checks = []
        for row in archive():
            counters = row["reader_ns"]
            if not counters:
                continue
            first = counters["2"][0]
            last = counters["3" if "3" in counters else "2"][1]
            self.assertTrue(all(0 <= a <= b for a, b in zip(first, last)))
            bound = mixed.queued_during_grace(counters)
            checks.append(f"example : ReaderProgress.lowerBound {last[2]-first[2]} {last[0]} "
                          f"1000000000 = {bound} := by decide")
        self.assertEqual(len(checks), 47)
        result = subprocess.run(["lean", "--stdin"], input=source + "\n".join(checks) + "\n",
                                text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("sorryAx", result.stdout)
