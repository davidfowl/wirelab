"""Synthetic worker and client timestamps for verified replies after a claim."""
from unittest import TestCase

from tests.library.busy_timeline import Event, MS
from tests.library.idle_slots import GET
from . import order, survivors


def event(ms, name, value=0, extra=0):
    return Event(ms * MS, 0, 4567, name, value, extra)


def sample(*, first=False, split=True, suffix=122, count=1, recheck=True, prior=None):
    # GET 1 usually starts in a buffered G. If logged separately instead,
    # its first read at 8 ms precedes its suffix attempt at 10 ms.
    sends = [2, suffix] if first else [2, 10, suffix]
    replies = [7, 125] if first else [7, 14, 125]
    client = dict(port=4567, sends=[s * MS for s in sends], replies=[r * MS for r in replies])
    if split:
        client["prefix"] = client["sends"].copy()
    trace = dict(split=split, clients=[client], waiter=dict(port=4568, start=110 * MS))
    buffered = split and not first and prior is None
    rows = [event(1, "accept"), event(3, "read", len(GET) + buffered), event(4, "resume"),
            event(5, "respond"), event(6, "replied")]
    if not first:
        if prior is not None:
            rows += [event(8, "read", prior), event(9, "resume")]
        rows += [event(12, "respond"), event(13, "replied")]
    rows += [event(15, "idle", 15), Event(114 * MS, -1, 0, "queued", 0, 0),
             event(115, "candidate", 15, 115), event(116, "retire", 15, 15)]
    if recheck:
        rows.append(event(117, "recheck_read", count))
    rows += [event(119, "read", count), event(120, "resume"), event(121, "cancelled"),
             event(123, "respond"), event(124, "replied")]
    return trace, rows


class Survivors(TestCase):
    def test_prefix_can_resume_before_suffix(self):
        for first, prior in ((True, None), (False, None), (False, 1)):
            for recheck in (False, True):
                with self.subTest(first=first, prior=prior, recheck=recheck):
                    worker, = survivors.collect(*sample(first=first, prior=prior, recheck=recheck))
                    self.assertEqual(worker["number"], 1 if first else 2)
                    self.assertEqual(worker["prefix"], (2 if first else 10) * MS)
                    self.assertEqual(worker["follow"], 122 * MS)
                    self.assertEqual(worker["recheck"], recheck)
                    self.assertEqual(order.classify(worker), "between")

    def test_suffix_bytes_require_an_attempt_before_the_read(self):
        for recheck, earliest in ((True, 117), (False, 119)):
            worker, = survivors.collect(*sample(suffix=earliest, count=2, recheck=recheck))
            self.assertEqual(worker["read_bytes"], 2)
            with self.assertRaises(ValueError):
                survivors.collect(*sample(suffix=earliest + 1, count=2, recheck=recheck))
        with self.assertRaises(ValueError):
            survivors.collect(*sample(prior=2))

    def test_bad_anchors(self):
        for kwargs in (dict(suffix=124), dict(count=0), dict(count=len(GET) + 2, suffix=110)):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                survivors.collect(*sample(**kwargs))
        for i in (0, 1):
            trace, rows = sample()
            trace["clients"][0]["prefix"][i] += 1
            with self.assertRaises(ValueError):
                survivors.collect(trace, rows)

    def test_bad_join(self):
        trace, rows = sample()
        for corrupt in (rows + [event(118, "read", 1)], rows + [event(9, "resume")],
                        [e for e in rows if e.ns != 12 * MS],
                        [event(117, "recheck_read", 2) if e.name == "recheck_read" else e for e in rows]):
            with self.assertRaises(ValueError):
                survivors.collect(trace, corrupt)

    def test_multiple_selections_are_unattributed(self):
        trace, rows = sample()
        rows.extend([event(225, "candidate", 125, 225), event(226, "retire", 125, 125)])
        self.assertEqual(survivors.collect(trace, rows), [])

    def test_whole_read_still_requires_attempt(self):
        worker, = survivors.collect(*sample(first=True, split=False, suffix=111))
        self.assertEqual(order.classify(worker), "after_attempt")
        with self.assertRaises(ValueError):
            survivors.collect(*sample(first=True, split=False))

    def test_compact_replay(self):
        worker, = survivors.collect(*sample())
        with self.assertRaises(ValueError):
            survivors.check(worker, False)
        for key, bad in (("previous_send", 11), ("prefix", 13), ("previous_respond", 15),
                         ("follow", 124), ("read_bytes", 2)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                survivors.check({**worker, key: bad if key == "read_bytes" else bad * MS}, True)
