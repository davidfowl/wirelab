"""Offline controls for the cleanup event stream and saved records."""
from contextlib import contextmanager
import os
from unittest import TestCase

from .events import CASES, quiet, released, summary, verify


@contextmanager
def pipe():
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb", buffering=0) as read, os.fdopen(writer, "wb", buffering=0) as write:
        yield read, write


class Events(TestCase):
    def test_retired_connections(self):
        with pipe() as (read, write):
            for _ in range(2):
                quiet(read)
                write.write(b"released\n")
                self.assertEqual(released(read), 1)
            quiet(read)

    def test_early_missing_and_extra(self):
        with pipe() as (read, write):
            with self.assertRaisesRegex(ValueError, "missing cleanup"):
                released(read, timeout=0)
            write.write(b"released\n")
            with self.assertRaisesRegex(ValueError, "unexpected cleanup"):
                quiet(read)
            write.write(b"released\n")
            with self.assertRaisesRegex(ValueError, "unexpected"):
                released(read)

    def test_shutdown_instead_of_release(self):
        with pipe() as (read, write):
            write.write(b"stopped\n")
            with self.assertRaisesRegex(ValueError, "unexpected event"):
                released(read)

    def setUp(self):
        counts = (0, 0, 0, 0, 0, 1, 1, 1, 2)
        self.rows = [{key: str(value) for key, value in summary(name, "a" * 64, count).items()}
                     for name, count in zip(CASES, counts, strict=True)]

    def test_replay(self):
        verify(iter(self.rows))
        with self.assertRaises(ValueError):
            verify(self.rows[:-1])
        for field, wrong in (("sha256", "b" * 64), ("full", "1"), ("expected", "2"),
                             ("connections", "2"), ("content_bytes", "0")):
            rows = self.rows.copy()
            rows[-2] = dict(rows[-2], **{field: wrong})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "event record"):
                verify(rows)

    def test_cleanup_per_connection(self):
        for index, wrong in ((0, "2"), (4, "1"), (5, "0"), (-2, "2"), (-1, "1")):
            rows = self.rows.copy()
            rows[index] = dict(rows[index], released=wrong)
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "cleanup count"):
                verify(rows)
