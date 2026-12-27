"""Reject changes that a normal Hello World result could conceal."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from .report import archive, backing, check


class Handoff(unittest.TestCase):
    def setUp(self):
        self.data = archive()
        self.byte = self.data["observe"][0]["events"]

    def test_recordings(self):
        check(self.data)
        self.assertEqual(sum(row[4] for row in self.byte), len(self.byte)*(len(self.byte)+1)//2)

    def test_observed_capacity_in_lean(self):
        guards = []
        for row in self.data["observe"]:
            if row["policy"] == "bounded":
                for _, n, source, cap, *_ in row["events"]:
                    guards.append(f"#guard HeadHandoff.kept {n} {source} == {cap}")
        self.assertEqual(len(guards), 331)
        proof = Path(__file__).with_name("Handoff.lean").read_text()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Replay.lean"
            path.write_text(proof + "\n" + "\n".join(guards))
            subprocess.run(["lean", "-DwarningAsError=true", path], check=True)

    def test_forgotten_prefix(self):
        self.byte[1][0] = 0
        with self.assertRaisesRegex(ValueError, "prefix length"):
            check(self.data)

    def test_hidden_cost(self):
        self.byte[1][4] = 0
        with self.assertRaisesRegex(ValueError, "handoff"):
            check(self.data)

    def test_move_violates_small_buffer_rule(self):
        # Substitute the real unconditional transfer for the first
        # bounded suspension. Both built the same valid request.
        rows = self.data["observe"]
        move, bounded = [r for r in rows if r["case"] == "byte"][1:]
        bounded["events"][0][2:5] = move["events"][0][2:5]
        with self.assertRaisesRegex(ValueError, "handoff"):
            check(self.data)

    def test_extended_deadline(self):
        self.byte[2][-1] += 1
        with self.assertRaisesRegex(ValueError, "deadline"):
            check(self.data)

    def test_missing_pipeline_reply(self):
        self.data["fragments"][0]["replies"] -= 1
        with self.assertRaisesRegex(ValueError, "paired replies"):
            check(self.data)

    def test_wrong_control(self):
        self.data["prompt"][0]["binary"] = self.data["prompt"][1]["binary"]
        with self.assertRaisesRegex(ValueError, "binary identity"):
            check(self.data)

    def test_same_core(self):
        self.data["fragments-apart"][0]["server_cpus"] = [0]
        with self.assertRaisesRegex(ValueError, "placement"):
            check(self.data)

    def test_strict_probe_target(self):
        self.data["fragments"][0]["periods"][0][1] = 10**9
        with self.assertRaisesRegex(ValueError, "probe"):
            check(self.data)


class ReadSize(unittest.TestCase):
    def setUp(self):
        self.data = archive(size=True)
        self.copy, self.spare, self.bounded = [
            row["events"] for row in self.data["observe"] if row["case"] == "byte"]

    def test_followup(self):
        check(self.data, size=True)
        # Both measurements reused these exact binaries, including the client.
        previous = archive()
        for name in ("fragments", "prompt"):
            def common(series):
                return {(r["arm"], r["binary"], r.get("load")) for r in series[name]
                        if r["arm"] in ("copy", "repeat", "bounded")}
            self.assertEqual(common(previous), common(self.data))

    def test_nominally_same_copies(self):
        # Copy and spare copy the same prefix. The original receive size
        # can still be distinguished by the next visit's first offer.
        self.spare[1][14] = self.copy[1][14]
        with self.assertRaisesRegex(ValueError, "receive size"):
            check(self.data, size=True)

    def test_missing_probe(self):
        self.bounded[1][10] = 1
        with self.assertRaisesRegex(ValueError, "receive count"):
            check(self.data, size=True)

    def test_prior_capacity(self):
        self.bounded[1][13] += 1
        with self.assertRaisesRegex(ValueError, "resumed buffer"):
            check(self.data, size=True)

    def test_allocator_class(self):
        bounded, rounded = (r["events"] for r in self.data["classes"] if r["case"] == "65")
        self.assertEqual(bounded[1][1:5], [66, 192, 66, 66])
        self.assertEqual(rounded[1][1:5], [66, 128, 128, 0])
        self.assertEqual([sum(e[4] > 0 for e in events) for events in (bounded, rounded)], [31, 1])
        # The target of Bytes.reserve alone predicts 130. Substitute
        # that value for the real capacity seen before the probe.
        bounded[1][15:] = [130, 64]
        bounded[1][11] = bounded[1][14] + 64
        with self.assertRaisesRegex(ValueError, "growth on read"):
            check(self.data, size=True)

    def test_matched_builds(self):
        row = self.data["rounded"]["prompt"][0]
        row["load"] = row["binary"]
        with self.assertRaisesRegex(ValueError, "binary identity"):
            check(self.data, size=True)

    def test_native_offers_in_lean(self):
        # Check the distinct arguments observed before the first and
        # last receive of each visit. Intermediate calls are aggregated.
        def growth_guard(cap, target, actual):
            return (f"#guard HeadHandoff.visible {backing(cap)} "
                    f"(HeadHandoff.candidate {cap} {target}) == {actual}")

        guards = set()
        for row in self.data["observe"] + self.data["classes"]:
            if row["policy"] == "copy":
                continue
            for event in row["events"]:
                n, source = event[1:3]
                initial, room, first, last_cap, last = event[12:]
                guards.add(f"#guard HeadHandoff.request {initial} {room} 8192 == {first}")
                guards.add(f"#guard HeadHandoff.request {n} {last_cap} 8192 == {last}")

                if initial and event[10] == 2:
                    guards.add(growth_guard(room, initial + first, last_cap))
                guards.add(growth_guard(last_cap, n + last, source))
                if row["policy"] == "rounded" and event[4]:
                    guards.add(f"#guard HeadHandoff.rounded {n} == {event[3]}")
        self.assertTrue(guards)
        proof = Path(__file__).with_name("Handoff.lean").read_text()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Offers.lean"
            path.write_text(proof + "\n" + "\n".join(sorted(guards)))
            subprocess.run(["lean", "-DwarningAsError=true", path], check=True)
