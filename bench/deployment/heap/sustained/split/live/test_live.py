import unittest
from .report import HERE, check, replay


class Heap(unittest.TestCase):
    def test_three_readers(self):
        data = replay(HERE.parent / "live.json")
        for name in ("both", "stock", "wait"):
            groups = data[name]["groups"]
            self.assertEqual(groups["otherInBucket"], {"Count": 1, "Bytes": 1560})
            self.assertEqual(groups["arrays8216"]["Count"], 17 if name == "both" else 2000)

    def test_one_size_per_type_is_wrong(self):
        data = replay(HERE.parent / "live.json")["both"]
        data["continuations"] = {"40": data["groups"]["continuations"]["Count"]}
        with self.assertRaisesRegex(ValueError, "continuation sizes"):
            check(data)

    def test_inflated_arrays(self):
        data = replay(HERE.parent / "live.json")["both"]
        groups = data["groups"]
        smaller = groups.pop("otherInBucket")
        for key, value in smaller.items():
            groups["arrays8216"][key] += value
        with self.assertRaisesRegex(ValueError, "byte array sizes"):
            check(data)
