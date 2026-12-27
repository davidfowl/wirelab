"""Exercise retained controls and observational limits of the new diagnostic."""
from copy import deepcopy
import subprocess
from unittest import TestCase
from unittest.mock import patch

from . import controls, frames, replay, interrupted
from .capture import HERE, pins


class Frames(TestCase):
    def test_ordered(self):
        first = dict(tasks=[[0], [10], [10]], bands=[1, 3, 1])
        middle = dict(tasks=[[1], [11], [10]], bands=[7, 5, 3])
        end = dict(tasks=[[2], [11], [10]], bands=[3, 3, 1])
        self.assertEqual(replay.classify([first, middle, end]),
                         [[1, 2, 1, 1, 1, 1], [1, 1, 1, 0, 0, 0]])

    def test_reader_reversed(self):
        first = dict(tasks=[[10]], bands=[1])
        with self.assertRaisesRegex(ValueError, "regressed"):
            replay.classify([first, dict(tasks=[[9]], bands=[3]), first])

    def test_wrong_position(self):
        proof = (HERE / "Pattern.lean").read_text()
        changed = proof.replace("(atByte % 251 + i) % 251", "i % 251")
        self.assertNotEqual(changed, proof)
        p = subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], text=True,
                           input=changed, capture_output=True, timeout=90)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("error:", p.stdout)

    def test_same_credit_strict(self):
        # Tight pass, safe pass, exactly one KiB over after the subtraction.
        cmd = ["lean", "-DwarningAsError=true", "--run", HERE / "Headroom.lean",
               "2800,3080", "2800,3072", "2804,3083"]
        self.assertEqual(subprocess.check_output(cmd, text=True, timeout=90).splitlines(),
                         ["true", "false", "true"])

    def test_prologue_scope(self):
        listing = "\n\n".join(f"0 <{name}>:\n  sub $0x80,%rsp" for name in frames.NAMES)
        self.assertEqual(frames.prologues(listing), [128, 128])
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            frames.prologues(listing + "\n\n" + listing)
        with self.assertRaisesRegex(ValueError, "missing"):
            frames.prologues(listing.replace("download", "other"))

    def test_last_offset(self):
        self.assertEqual((40 * controls.BLOCK) % 251 + controls.BLOCK, 16634)
        self.assertEqual(bytes(range(251))[250], 250)
        self.assertNotEqual((40 * controls.BLOCK) % 251, 0)

    def test_send_result_separate(self):
        line = 'sendto(5<TCP:[9]>, ""..., 100, MSG_NOSIGNAL, NULL, 0) = 99'
        self.assertEqual(controls.counts([line]), [[100, 99]])
        with self.assertRaisesRegex(ValueError, "TCP write"):
            controls.counts([line.replace("sendto", "write")])


class Evidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hashes = pins()
        cls.rows = list(controls.prior.records(HERE / "controls/downloads.jsonl"))

    def setUp(self):
        self.samples = deepcopy(self.rows)

    def check(self):
        controls.check_writes(self.samples, self.hashes)

    def test_short_send(self):
        self.samples[1]["writes"][2][1] -= 1
        with self.assertRaisesRegex(ValueError, "short send"):
            self.check()

    def test_same_length_different_schedule(self):
        self.samples[1]["writes"][-2:] = [[16383, 16383], [2, 2]]
        with self.assertRaisesRegex(ValueError, "boundary"):
            self.check()

    def test_reverse(self):
        self.samples.reverse()
        with self.assertRaisesRegex(ValueError, "identity"):
            self.check()

    def test_missing(self):
        self.samples.pop()
        with self.assertRaises(ValueError):
            self.check()

    def test_equal_width_can_hide_wrong_bytes(self):
        # Restarting the pattern in each write breaks every offset
        # after zero until the cycle returns. The width check alone passes.
        pattern = bytes(range(251)) * controls.BLOCK + b"\0"
        bad = b"".join(pattern[:size] for size, _ in self.samples[1]["writes"][1:])
        self.assertEqual(len(bad), len(pattern))
        self.assertNotEqual(bad[controls.BLOCK], pattern[controls.BLOCK])
        self.check()


class Interrupted(TestCase):
    def test_preserves_failure(self):
        interrupted.check()

    def test_missing_flag(self):
        records = interrupted.paired.records

        def damaged(file):
            values = records(file)
            return values[:-1] if file.name == "inherit.jsonl" else values
        with patch.object(interrupted.paired, "records", damaged), self.assertRaisesRegex(
                ValueError, "interrupted cut"):
            interrupted.check()

    def test_omitted_miss(self):
        load = interrupted.paired.load

        def altered(path):
            data = load(path)
            data[0][0]["misses"] = 0
            return data
        with patch.object(interrupted.paired, "load", altered), self.assertRaisesRegex(
                ValueError, "missing driver miss"):
            interrupted.check()
