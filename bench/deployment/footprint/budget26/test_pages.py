from unittest import TestCase

from . import pages


def point(total, anon):
    return dict(Pss=total, Pss_Anon=anon, Pss_File=total - anon, Pss_Shmem=0)


class ResidentPages(TestCase):
    def test_components_follow_total(self):
        pairs = {1: point(10, 1), 2: point(20, 17), 3: point(30, 24), 4: point(40, 2)}
        self.assertEqual(pages.middle(pairs), ((2, 3), (25, 20.5, 4.5, 0)))

    def test_ties_use_batch_order(self):
        pairs = {b: point(10, b) for b in (4, 2, 1, 3)}
        self.assertEqual(pages.middle(pairs)[0], (2, 3))
        del pairs[1]
        with self.assertRaises(ValueError):
            pages.middle(pairs)

    def test_pair_before_ranking(self):
        rows = []
        # Same-batch gaps range from 8 to 18. Ranking each arm first would give six gaps of 13.
        for b in range(1, 7):
            for arm, x in (("nginx", 100 + b), ("combined2", 120 - b)):
                rows.append(dict(batch=b, server=arm, senders=4, end=point(x, 50)))
        gaps = pages.paired(rows[::-1], 4)
        self.assertEqual(gaps[1]["Pss"], 18)
        self.assertEqual(gaps[6]["Pss"], 8)
        self.assertEqual(pages.middle(gaps), ((4, 3), (13, 0, 13, 0)))

    def test_negative_rounding_remainder(self):
        self.assertEqual(pages.breakdown((180, -1385, 1572, 0)), (180, -1385, 1572, 0, -7))

    def test_skip_probes_and_keep_equal_minima(self):
        rows = {}
        for batch in range(5):
            for arm in pages.factors.run.ARMS:
                sample = {"pss": point(100 if batch else 1, 1)}
                rows[batch, arm] = dict(cycles=[dict(end=sample)] * 3, empty=sample)
        winners = list(pages.checkpoints(rows))
        self.assertEqual(len(winners), len(pages.factors.run.ARMS) * 4)
        for _, _, batches, parts in winners:
            self.assertEqual(batches, (2, 3))
            self.assertEqual(parts[0], 100)
