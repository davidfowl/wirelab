from contextlib import redirect_stdout
from io import StringIO
import unittest

from .report import HERE, allocations, collections, read, report


class IntegrationTests(unittest.TestCase):
    def test_recordings(self):
        with redirect_stdout(StringIO()):
            report(HERE)
            report(HERE / "runtime")

    def test_corrupt_interval(self):
        rows = read(HERE / "meter.csv")
        signatures = {r["case"]: r["signature"] for r in read(HERE.parent / "dispatch/socket.csv")}
        for malformed in (rows[:-1], rows + rows[:1], list(reversed(rows)),
                          [dict(rows[0], n="64"), *rows[1:]],
                          [dict(rows[0], allocated_bytes="0"), *rows[1:]],
                          [dict(rows[0], signature="changed"), *rows[1:]]):
            with self.assertRaises(ValueError):
                allocations(malformed, signatures)

    def test_corrupt_collection(self):
        rows = read(HERE / "collection.csv")
        signatures = {r["case"]: r["signature"] for r in read(HERE / "repeat.csv")}
        for field, value in (("signature", "changed"), ("n", "0"), ("heap", "0"), ("committed", "1"),
                             ("gen0", "-1"), ("post_kib", "0"), ("dirty_kib", "0")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                collections([dict(rows[0], **{field: value}), *rows[1:]], signatures)
