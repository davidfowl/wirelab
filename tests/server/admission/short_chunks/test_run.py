"""The last grant and the two-byte probe alone cannot identify an early refund."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from tests.server.admission.short_chunks.run import check, replay

HERE = Path(__file__).resolve().parent


def captures():
    for file in sorted(HERE.glob("*.jsonl")):
        yield file.stem.split("-")[0], file


def pair(name):
    return list(map(json.loads, (HERE / f"{name}.jsonl").read_text().splitlines()))


class Histories(unittest.TestCase):
    def test_only_paused_one_byte_probe_changes(self):
        for name, file in captures():
            baseline, mutant = [record["rows"] for record in pair(file.stem)]
            check(baseline, False)
            check(mutant, True)
            with self.assertRaises(ValueError):
                check(mutant, False)
            for row in mutant:
                if row["chunked"]:
                    self.assertEqual(row["during"][0], 100)
                    row["during"][0] = 503
            self.assertEqual(mutant, baseline)

    def test_bad_boundary(self):
        for key, value in (("extra", 100), ("before", [100, 503]),
                           ("during", [503, 100]), ("fail", 0)):
            rows = pair("blood")[0]["rows"]
            rows[2][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(rows, False)

    def test_build_pair(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            path = Path(tmp) / "copy.jsonl"
            for name, file in captures():
                replay(name, file, file)
                first, second = pair(file.stem)
                second["hashes"] = first["hashes"]
                for records in ([first], [second, first], [first, second]):
                    path.write_text("".join(json.dumps(r) + "\n" for r in records))
                    with self.assertRaises(ValueError):
                        replay(name, path)

    def test_exchanged_hashes_need_reference(self):
        # Neither the socket results nor the shape of two hashes can
        # distinguish a consistent exchange of build identities.
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            path = Path(tmp) / "swapped.jsonl"
            for name, file in captures():
                first, second = pair(file.stem)
                first["hashes"], second["hashes"] = second["hashes"], first["hashes"]
                path.write_text("".join(json.dumps(r) + "\n" for r in (first, second)))
                replay(name, path)
                with self.assertRaisesRegex(ValueError, "reference builds"):
                    replay(name, path, file)

    def test_native_matrix(self):
        # A glob alone silently drops a missing implementation or revision.
        with redirect_stdout(StringIO()):
            for revision in ("46e8eb6", "170cfff"):
                for name in ("csharp", "blood", "rattle"):
                    with self.subTest(revision=revision, name=name):
                        stem = f"{name}-{revision}"
                        replay(name, HERE / f"{stem}.jsonl")
                        for original, current in zip(pair("blood"), pair(stem), strict=True):
                            self.assertEqual(original["rows"], current["rows"])

    def test_reader_refresh(self):
        current = HERE / "csharp-refresh.jsonl"
        with redirect_stdout(StringIO()):
            replay("csharp", current)
        for old, new in zip(pair("csharp"), pair("csharp-refresh"), strict=True):
            self.assertEqual(old["rows"], new["rows"])
            self.assertNotEqual(old["hashes"]["Http11.dll"], new["hashes"]["Http11.dll"])
