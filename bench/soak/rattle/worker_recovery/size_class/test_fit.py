"""Preserve the held schedule, binary identity and allocation counterexamples."""
import csv
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import compare, capacity, paused
from ..room import replay as room
from ..room.eight.refund.parked import capture as credit, replay


class Fit(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins = dict(zip(compare.ARMS, (compare.HERE / "sha256").read_text().split(), strict=True))
        cls.folder = compare.HERE / "held"
        cls.release = compare.HERE / "refund"
        cls.accepted = compare.HERE / "accepted"
        cls.release_pins = dict(zip(compare.REFUND, (cls.release / "sha256").read_text().split(), strict=True))
        with (compare.HERE / "capacity.csv").open() as stream:
            next(stream)
            next(stream)
            cls.probes = [tuple(map(int, row)) for row in csv.reader(stream)]

    def test_short_upload_fails_before_network(self):
        with self.assertRaisesRegex(ValueError, "short payload"):
            next(paused.trial(None, "fixed", credit.PATTERN, b""))

    def test_paused_cost(self):
        pins = paused.archive_pins()
        for path, count, acked in [("paused.csv", 224, False), ("acked.csv", 32, True)]:
            with self.subTest(path=path), (compare.HERE / path).open() as stream:
                reader = csv.reader(stream)
                self.assertEqual(tuple(next(reader)), paused.FIELDS)
                rows = list(reader)
                self.assertEqual(len(rows), count)
                paused.verify(rows, pins, acked=acked)
                rows[2][4] = str(credit.CAPACITY)
                with self.assertRaisesRegex(ValueError, "lost credit"):
                    paused.verify(rows, pins, acked=acked)

    def test_sizes(self):
        capacity.replay()

    def test_additional_capacities(self):
        pins = paused.archive_pins()
        for arm in ("refund", "accepted"):
            with self.subTest(arm=arm), (compare.HERE / arm / "capacity.csv").open() as stream:
                self.assertEqual(next(stream).split(), ["#", "sha256", pins["ordinary"], pins[arm]])
                rows = csv.reader(stream)
                self.assertEqual(tuple(next(rows)), capacity.HEADER)
                capacity.verify(rows)

    def test_ordinary_cannot_stand_in_for_fit(self):
        for chunks in (0, 1):
            rows = [(kind, n, ordinary, ordinary if kind == chunks else fit)
                    for kind, n, ordinary, fit in self.probes]
            with self.subTest(chunked=chunks), self.assertRaises(ValueError):
                capacity.verify(rows)

    def test_charge_is_not_a_reason_to_grow_a_one_byte_body(self):
        rows = [(kind, n, ordinary, capacity.sizes.LIMIT if kind and n == 1 else fit)
                for kind, n, ordinary, fit in self.probes]
        with self.assertRaisesRegex(ValueError, "tiny preallocation"):
            capacity.verify(rows)

    def test_byte_vector_minimum(self):
        rows = [(kind, n, ordinary, 1 if n == 1 else fit)
                for kind, n, ordinary, fit in self.probes]
        with self.assertRaisesRegex(ValueError, "candidate bounds"):
            capacity.verify(rows)

    def test_candidate_must_cover_the_decoded_body(self):
        rows = [(kind, n, ordinary, n - 1 if n > capacity.SMALL else fit)
                for kind, n, ordinary, fit in self.probes]
        with self.assertRaisesRegex(ValueError, "candidate bounds"):
            capacity.verify(rows)

    def test_parked(self):
        proof = replay.projected()
        for arm, digest in paused.archive_pins().items():
            rows = replay.records(compare.HERE / f"{arm}-credit.jsonl")
            self.assertEqual([(r["workers"], r["first"]) for r in rows],
                             [(4, "fixed"), (4, "chunks"), (1, "fixed"), (1, "chunks")])
            for r in rows:
                credit.check(r)
                self.assertEqual((r["name"], r["hashes"]), ("Rattle", [digest]))
                offset = 4 if r["first"] == "fixed" else 6
                self.assertEqual(r["free"], proof[:4] + [proof[3]] + proof[offset:offset+2])

    def test_held(self):
        rows = list(compare.verify(self.folder, self.pins))
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(r["gets"] for r in rows), 2880)
        self.assertEqual(sum(r["served"] for r in rows), 5184)
        self.assertEqual(sum(r["errors"] for r in rows), 0)

    def test_turnover(self):
        trials = room.verify(*room.data(compare.HERE / "turnover"), *self.pins.values(), eight=True)
        self.assertEqual(len(trials), 20)
        self.assertEqual(sum(t["served"] for t in trials), 6480)
        for build, growth, peak in (("baseline", 7, 6), ("bounded", 4, 3)):
            group = [t for t in trials if t["build"] == build]
            self.assertEqual(sum(t["cold_miss"] for t in group), growth)
            self.assertEqual(sum(t["over_plan"] for t in group), peak)
            self.assertEqual(sum(t["over64"] for t in group), 0)

    def test_held_refund(self):
        rows = list(compare.verify(self.release / "held", self.release_pins, compare.REFUND))
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(r["gets"] for r in rows), 2880)
        self.assertEqual(sum(r["served"] for r in rows), 5184)
        for metric in ("cold_miss", "over_plan", "over64", "errors"):
            self.assertEqual(sum(r[metric] for r in rows), 0)

    def test_refund_turnover_uses_unrounded_threshold(self):
        trials = room.verify(*room.data(self.release / "turnover"), *self.release_pins.values(), eight=True)
        self.assertEqual(len(trials), 20)
        self.assertEqual(sum(t["served"] for t in trials), 6480)
        self.assertEqual((trials[2]["growth"], trials[2]["cold_miss"]), (10.0, 1))
        self.assertEqual(trials[2]["peak"] - trials[2]["ceiling_kib"], 4)
        for build, growth in (("baseline", 4), ("bounded", 2)):
            group = [t for t in trials if t["build"] == build]
            self.assertEqual(sum(t["cold_miss"] for t in group), growth)
            self.assertEqual(sum(t["over_plan"] for t in group), 1)
            self.assertEqual(sum(t["over64"] for t in group), 0)

    def test_held_accepted(self):
        pins = paused.archive_pins()
        pair = {arm: pins[arm] for arm in compare.ACCEPTED}
        rows = list(compare.verify(self.accepted / "held", pair, compare.ACCEPTED))
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(r["gets"] for r in rows), 2880)
        self.assertEqual(sum(r["served"] for r in rows), 5184)
        self.assertEqual(sum(r["errors"] for r in rows), 0)

    def test_accepted_turnover(self):
        pins = paused.archive_pins()
        trials = room.verify(*room.data(self.accepted / "turnover"), pins["refund"],
                             pins["accepted"], eight=True)
        self.assertEqual(len(trials), 20)
        self.assertEqual(sum(t["served"] for t in trials), 6480)
        missed = [(t["start"], t["build"], t["work"]) for t in trials if t["cold_miss"]]
        self.assertEqual(missed, [(6, "bounded", "chunks_rotate"), (17, "bounded", "fixed_rotate")])
        for metric in ("over_plan", "over64", "errors"):
            self.assertEqual(sum(t[metric] for t in trials), 0)

    def test_swapped_binaries(self):
        swapped = dict(zip(compare.ARMS, reversed(self.pins.values())))
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            next(compare.verify(self.folder, swapped))

    def test_release_before_first_pause(self):
        with TemporaryDirectory() as temp:
            copy = Path(temp) / "1-ordinary"
            shutil.copytree(self.folder / copy.name, copy)
            windows = copy / "fixed-windows.csv"
            with windows.open() as f:
                reader = csv.DictReader(f)
                rows = list(reader)
            rows[0]["released"] = rows[0]["trigger"]
            with windows.open("w") as f:
                writer = csv.DictWriter(f, fieldnames=reader.fieldnames)
                writer.writeheader()
                writer.writerows(rows)
            with self.assertRaisesRegex(ValueError, "early or stale release"):
                next(compare.verify(copy.parent, self.pins))
