import json
import io
from contextlib import redirect_stdout
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from bench.csharp.held_chunks import run


class Observation(unittest.TestCase):
    def test_revert(self):
        source = run.ROOT / "src/csharp"
        with self.assertRaisesRegex(ValueError, "private library"):
            run.revert(source)
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            for name in ("HttpResponseBody.cs", "ResponseBuffer.cs"):
                shutil.copyfile(source / name, lib / name)
            run.revert(lib)
            self.assertIn("buffer.Fill(length, writer);", (lib / "HttpResponseBody.cs").read_text())
            buffer = (lib / "ResponseBuffer.cs").read_text()
            self.assertIn("Fill(int length, ResponseBodyWriter writer)", buffer)
            self.assertIn("Span<byte> destination = Reserve(length);", buffer)
            with self.assertRaisesRegex(ValueError, "Expected 1 occurrences"):
                run.revert(lib)

    def test_merged_capture(self):
        fixture = run.HERE / "fixture"
        original = json.loads((fixture / "builds.json").read_text())
        merged = json.loads((fixture / "merged.json").read_text())
        for mode in ("stock", "aligned", "early"):
            self.assertNotEqual(original[mode]["Http11.dll"], merged[mode]["Http11.dll"])
            self.assertEqual(merged[mode]["capture"], run.digest(fixture, mode))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "copy"
            shutil.copytree(fixture, folder)
            shutil.copyfile(folder / "merged.json", folder / "builds.json")
            with redirect_stdout(io.StringIO()):
                run.replay(folder)

    def test_schedule(self):
        rows = (run.HERE / "fixture/stock.csv").read_text().splitlines()
        for mutation in (rows[:-1], rows + [rows[-1]], [rows[0], rows[2], rows[1], *rows[3:]],
                         [rows[0], rows[1][:-1] + "8", *rows[2:]]):
            with self.assertRaises(ValueError):
                list(run.statements("\n".join(mutation), False))

    def test_unchanged_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "copy"
            shutil.copytree(run.HERE / "fixture", folder)
            file = folder / "builds.json"
            info = json.loads(file.read_text())
            info["early"] = info["stock"]
            file.write_text(json.dumps(info))
            with self.assertRaisesRegex(ValueError, "different library"):
                run.replay(folder)

    def test_swapped_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "copy"
            shutil.copytree(run.HERE / "fixture", folder)
            file = folder / "builds.json"
            info = json.loads(file.read_text())
            info["stock"], info["aligned"] = info["aligned"], info["stock"]
            file.write_text(json.dumps(info))
            with self.assertRaisesRegex(ValueError, "Capture mismatch"):
                run.replay(folder)

    def test_oversized_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "copy"
            shutil.copytree(run.HERE / "fixture", folder)
            (folder / "early.txt").write_text("Expected one live rental 999999999999999 (65536 bytes)\n")
            with self.assertRaisesRegex(ValueError, "Missing negative control"):
                run.replay(folder)

    def test_returned_storage_is_not_live(self):
        # Keep the total rented and returned unchanged. Count a replaced
        # rental as still held. The equation rented = held + early survives.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "copy"
            shutil.copytree(run.HERE / "fixture", folder)
            file = folder / "stock.csv"
            file.write_text(file.read_text().replace(",1048576,1572864,524288,",
                                                     ",1572864,1572864,0,", 1))
            manifest = folder / "builds.json"
            info = json.loads(manifest.read_text())
            info["stock"]["capture"] = run.digest(folder, "stock")
            manifest.write_text(json.dumps(info))
            with redirect_stdout(io.StringIO()), self.assertRaises(subprocess.CalledProcessError) as error:
                run.replay(folder)
            self.assertIn("is false", error.exception.stdout)
