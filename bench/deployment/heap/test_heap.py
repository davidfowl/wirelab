"""Check the archive and make sure distorted measurements cannot pass replay."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .report import HERE, ENGINES, KINDS, SIZE, group, reduce_heap, validate, validate_watch


class Measurements(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((HERE / "profiles.json").read_text())
        self.watch = json.loads((HERE / "watch/profiles.json").read_text())

    def test_saved(self):
        validate(self.data)
        validate_watch(self.watch)
        group(HERE / "idle.jsonl", ENGINES)
        for folder in (HERE, HERE / "watch"):
            group(folder / "wake.jsonl", KINDS)
        group(HERE / "watch/active.jsonl", KINDS, active=True)
        held = self.data["open"]["owners"]
        self.assertEqual([held[k] for k in ("inputs", "outputs", "receiveInputs")], [SIZE] * 3)
        for name in ("both", "closed"):
            owners = self.data[name]["owners"]
            self.assertEqual(owners["buffers"], owners["pooled"])

    def test_same_size(self):
        text = """  100,000  GC Heap bytes
          8,216   9  System.Int32[] (Bytes > 1K)
          8,216   3  System.Byte[] (Bytes > 1K)
          4,120   2  System.Byte[] (Bytes > 1K)
            232   1  Wire  [Http11.dll]
        """
        self.assertEqual(reduce_heap(text), dict(live=100000, arrays=3, wires=1))

    def test_owners(self):
        owners = self.data["open"]["owners"]
        for key in ("disposed", "receiveInputs", "pooled", "buffers"):
            owners[key] += 1
            with self.assertRaises(ValueError, msg=key):
                validate(self.data)
            owners[key] -= 1
        owners.update(other=-1, pooled=1)
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_natural(self):
        trace = self.data["trace"]
        trace["eventsLost"] = 1
        with self.assertRaises(ValueError):
            validate(self.data)
        trace["eventsLost"] = 0
        trace["starts"]["induced"][0] = 1
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_fallback(self):
        self.watch["wait"]["watchers"] = 0
        with self.assertRaises(ValueError):
            validate_watch(self.watch)

    def test_wake(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "trial"
            for change in ("reply", "repeat", "order", "lost"):
                rows = list(map(json.loads, (HERE / "wake.jsonl").read_text().splitlines()))
                if change == "reply":
                    rows[0]["burst"]["checked"] -= 1
                elif change == "repeat":
                    for row in rows:
                        if row["server"] == "repeat":
                            row["app"] = "0" * 64
                elif change == "order":
                    rows.reverse()
                else:
                    rows.pop()
                path.write_text("".join(json.dumps(r) + "\n" for r in rows))
                with self.assertRaises(ValueError, msg=change):
                    group(path, KINDS)
