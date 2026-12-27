import unittest

from .identity import verify
from .report import HERE, METRICS, blocks, comparison, read, replay, values


class Timing(unittest.TestCase):
    def test_both_captures(self):
        for name in ("labelled", "review"):
            rows = read(HERE / (name + ".jsonl.xz"))
            for row in rows:
                verify(row, name == "labelled")
            for subset in replay.split(rows).values():
                samples = list(replay.followers.samples(subset, replay.ORDER))
                for q in (1, 128):
                    selected = [(r, t) for r, t in samples if r["queued"] == q]
                    self.assertEqual(len(blocks(selected)), 12)
                    with self.assertRaisesRegex(ValueError, "unmatched"):
                        blocks(selected[1:])

    def test_same_label_different_owner(self):
        row = dict(arm="first", launch="captured", ownerOptions=4)
        with self.assertRaisesRegex(ValueError, "library options"):
            verify(row)
        del row["ownerOptions"]
        with self.assertRaisesRegex(ValueError, "library options"):
            verify(row)
        # The older driver alone could not distinguish the builds.
        verify(row, labelled=True)

    def test_consistent_relabelling_is_not_authenticated(self):
        rows = read(HERE / "review.jsonl.xz")
        for row in rows:
            if row["arm"] == "first":
                row["hashes"][1] = "a" * 64
            verify(row)
        # No independently trusted digest. The options check complements
        # the continuity check but cannot catch this replacement.
        replay.split(rows)
        rows[0]["hashes"][1] = "b" * 64
        with self.assertRaisesRegex(ValueError, "changed listener"):
            replay.split(rows)

    def test_stored_option_is_integer(self):
        with self.assertRaisesRegex(ValueError, "library options"):
            verify(dict(arm="async", launch="stored", ownerOptions=False))

    def test_tail_is_within_process(self):
        samples = [dict(accepted=0, front=i, reply=i, last=i+1) for i in reversed(range(25))]
        row = dict(processCpuMs=1, processAllocatedBytes=2, clientCpuNs=3)
        v = values(row, samples)
        self.assertEqual((v["dispatch"], v["reply"], v["reply95"], v["last95"]), (12, 12, 23, 24))

    def test_cost_of_earlier_reply_stays_in_its_block(self):
        a, b = (dict.fromkeys(METRICS, n) for n in (10, 12))
        c = dict(a, accepted=8, reply=7, last=15)
        d = comparison([("async", a), ("first", c), ("async", b)])
        # A two-unit lead merely ties the two-unit control spread.
        self.assertEqual((d["accepted"], d["reply"], d["last"]), ("unclear", "lower", "higher"))
        with self.assertRaises(ValueError):
            comparison([("first", a), ("first", c), ("async", b)])
