"""Controls for build references, mixed artifacts and EOF outcomes."""
from collections import Counter
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import build, check, pins


class Replay(unittest.TestCase):
    def test_reference(self):
        with TemporaryDirectory() as folder:
            tree = Path(folder)
            library = tree / "src/csharp/Http11/bin/Release/net11.0/Http11.dll"
            rsp = tree / build.STORE / "obj/Release/net11.0/linux-x64/native/Store.ilc.rsp"
            rsp.parent.mkdir(parents=True)
            options = [
                "obj/Release/net11.0/linux-x64/Store.dll", "-O",
                "-o:obj/Release/net11.0/linux-x64/native/Store.o",
                "--targetos:linux", "--targetarch:x64", "--runtimeopt:gcServer=1",
                "--feature:System.Runtime.CompilerServices.RuntimeFeature.IsDynamicCodeSupported=false",
                f"-r:{library}",
            ]
            rsp.write_text("\n".join(options))
            self.assertEqual(build.compiler_input(tree), library)
            for changed in (options[:-1], options + options[-1:], options[:-1] + ["-r:jit/Http11.dll"],
                            options + ["--runtimeopt:gcServer=0"], options + ["--targetarch:arm64"]):
                rsp.write_text("\n".join(changed))
                with self.assertRaises(ValueError):
                    build.compiler_input(tree)

    def test_mixed_pair(self):
        source = Path(os.environ["WIRELAB_NATIVE_PAIR"]).resolve()
        pins.check(source)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "inline").symlink_to(source / "inline")
            (root / "stock").mkdir()
            files = ("Store", "Http11.dll", "Http11.pdb")
            for file in files:
                (root / "stock" / file).symlink_to(source / "stock" / file)
            for file in files:
                wrong = root / "stock" / file
                wrong.unlink()
                wrong.symlink_to(source / "inline" / file)
                with self.assertRaisesRegex(ValueError, f"stock/{file} hash changed"):
                    pins.check(root)
                wrong.unlink()
                wrong.symlink_to(source / "stock" / file)

    def test_cuts(self):
        cases = list(check.cuts())
        self.assertEqual(len(set(cases)), len(cases))
        self.assertEqual(Counter(x[2] for x in cases), {None: 10, 400: 515, 200: 10})
        for prefix, status in ((b"", None), (b"\r", 400), (b"\r\n", None),
                               (b"\r\nG", 400), (check.GET, 200)):
            for prior, wait in ((0, False), (1, False), (2, False), (1, True), (2, True)):
                self.assertIn((prior, prefix, status, wait), cases)
