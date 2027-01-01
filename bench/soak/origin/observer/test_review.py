"""Exercise the restore path with synthetic receipts. Never download or change trial data."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import ANY, patch
from zipfile import ZipFile

from . import review


def bundle(files, duplicate=None):
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, contents in files.items():
            member = tarfile.TarInfo("./" + name)
            member.size = len(contents)
            archive.addfile(member, BytesIO(contents))
            if name == duplicate:
                archive.addfile(member, BytesIO(contents))
    return buffer.getvalue()


class Restore(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.files = {
            "receipt": f"verify {review.STRICT[1]} {review.run.RC10} 1".encode(),
            "exit.txt": b"1",
            "verify.log": b"ThreadSanitizer: unexpected memory mapping\nFAIL thread\n",
            "guest.log": b"private test data",
        }

    def package(self):
        data = bundle(self.files)
        path = self.folder / "1.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("results.tgz", data)
        return sha256(path.read_bytes()).hexdigest(), sha256(data).hexdigest()

    def check(self):
        expected = (1, review.STRICT[1], 1, *self.package())
        output = StringIO()
        with patch.object(review, "STRICT", expected), redirect_stdout(output):
            review.strict_failure(self.folder)
        return output.getvalue()

    def test_prebuild_failure_preserved_without_logs(self):
        self.assertEqual(self.check(), "Artifact 1, recorded exit 1: TSan startup failed before the strict DLL\n")

    def test_both_digests_are_mandatory(self):
        outer, inner = self.package()
        for pair in ((outer, "0" * 64), ("0" * 64, inner)):
            with self.assertRaisesRegex(ValueError, "digest"):
                review.bundle_bytes(self.folder, 1, *pair)

    def test_different_revision_exit_or_stage(self):
        original = self.files
        for key, value in (("receipt", original["receipt"].replace(review.run.RC10.encode(), b"0" * 40)),
                           ("exit.txt", b"0"), ("verify.log", b"FAIL thread"),
                           ("Http11.dll", b"later build"), ("strict.sha256", b"later digest")):
            self.files = original | {key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()


class StrictResult(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.path, self.writer = folder / "results.tgz", folder / "writer.zip"
        # No invalid case may reach the DLL comparison or fail merely because
        # its synthetic writer does not exist.
        self.enterContext(patch.object(review.guest, "compare", side_effect=AssertionError("unexpected comparison")))
        self.harness = "e" * 40
        dll = b"synthetic strict library"
        digest = sha256(dll).hexdigest()
        self.enterContext(patch.object(review, "GUEST_DLL", digest))
        rc = review.run.RC10
        sdk = ("11.0.101\nMicrosoft.AspNetCore.App 11.0.1 [synthetic]\n"
               "Microsoft.NETCore.App 11.0.1 [synthetic]\n")
        clang = ("Ubuntu clang version 19.1.1 (1ubuntu1~24.04.2)\nTarget: x86_64-pc-linux-gnu\n"
                 "Thread model: posix\nInstalledDir: /synthetic/bin\n")
        self.header = (f"{rc}\n7.0.0-1000-azure\n{clang}{'a' * 64}  /usr/bin/clang-19\n"
                       f"{'b' * 64}  /synthetic/libclang_rt.tsan-x86_64.a\n")
        self.modes = [(f"Checking C17 quiet sockets and IPv6 admission ({mode})\n"
                       "quiet seat 80 bytes, active session 211928 bytes, one spare per worker\n"
                       f"IPv4 mapping, IPv6 /64 and live loopback admission passed\nPASS {mode}\n")
                      for mode in ("release", "address", "undefined", "thread")]
        server = "two-write schedules on the Lean body preserved the following request\n"
        client = "accepted Lean trailer fixture at three write widths with exact next response\n"
        final = "".join(f"'ResponseFieldScan.{key}' depends on axioms: [propext, Quot.sound]\n"
                        for key in ("partition", "exact", "interior", "skippedBlock"))
        self.files = {
            "receipt": f"verify {self.harness} {rc} 0\n".encode(),
            "exit.txt": b"0\n",
            "guest.log": b"synthetic guest",
            "machine.txt": (f"azure-verify\n{self.harness}\n7.0.0-1000-azure\nCPU(s): 8\n{rc}\n"
                            f"{review.NATIVE_SHA}  verify.sh\n{'c' * 64}  ../.tools/rattle/rattle/build/rattle\n"
                            f"Python 3.12.3\n{sdk}").encode(),
            "c17.log": (self.header + "".join(self.modes)).encode(),
            "verify.log": (sdk + clang + "PASS compiler\nPASS readelf\nPASS C17-epoll\n"
                           "PASS address\nPASS undefined\nPASS thread\nPASS Lean\nPASS leanc\nPASS CBMC\nPASS Frama-C\n"
                           f"{'c' * 64}  ../.tools/rattle/rattle/build/rattle\n"
                           f"{'d' * 64}  src/rattle/bazel-bin/wire\n"
                           "48 decisions from src/rattle/bazel-bin/wire agree with Lean\n"
                           "Lean rejected treating a complete trailer section as a proper prefix\n"
                           + 3 * server + 6 * client + final).encode(),
            "Http11.dll": dll,
            "strict.sha256": f"{digest}  Http11.dll\n".encode(),
        }

    def check(self, *, digest=None, duplicate=None):
        data = bundle(self.files, duplicate)
        self.path.write_bytes(data)
        with redirect_stdout(StringIO()):
            review.strict_result(self.path, digest or sha256(data).hexdigest(), self.harness, self.writer)

    def test_complete_bundle_compares_the_saved_dll(self):
        with patch.object(review.guest, "compare") as compare:
            compare.side_effect = lambda _, path: self.assertEqual(path.read_bytes(), self.files["Http11.dll"])
            self.check()
            compare.assert_called_once_with(self.writer, ANY)

    def test_require_original_digest_and_unique_inputs(self):
        with self.assertRaises(ValueError):
            self.check(digest="0" * 64)
        for key in ("c17.log", "Http11.dll", "receipt"):
            with self.subTest(duplicate=key), self.assertRaises(ValueError):
                self.check(duplicate=key)

    def test_require_all_four_c17_modes_once_in_order(self):
        with patch.dict(self.files), self.assertRaises(ValueError):
            del self.files["c17.log"]
            self.check()
        for order in ((0, 1, 2), (0, 1, 2, 3, 3), (0, 2, 1, 3)):
            self.files["c17.log"] = (self.header + "".join(self.modes[i] for i in order)).encode()
            with self.subTest(order=order), self.assertRaises(ValueError):
                self.check()

    def test_require_the_same_native_toolchain(self):
        original = self.files["verify.log"]
        for old, new in ((b"c" * 64, b"f" * 64), (b"d" * 64, b"missing"),
                         (b"11.0.101", b"11.0.102"), (b"Microsoft.NETCore.App 11.0.1", b"Microsoft.NETCore.App 11.0.2"),
                         (b"src/rattle/bazel-bin/wire", b"src/rattle/compat")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.files["verify.log"] = original.replace(old, new)
                self.check()

    def test_native_work_cannot_precede_preflight_or_skip_live_trailers(self):
        raw = self.files["verify.log"]
        mark = b"48 decisions from src/rattle/bazel-bin/wire agree with Lean\n"
        moved = raw.replace(mark, b"").replace(b"PASS compiler", mark + b"PASS compiler")
        for record in (moved, raw.replace(b"accepted Lean trailer fixture", b"missing", 1)):
            self.files["verify.log"] = record
            with self.assertRaises(ValueError):
                self.check()

    def test_nonzero_exit_and_mismatched_evidence(self):
        files = self.files
        late = files["receipt"].removesuffix(b"0\n") + b"1\n"
        harness = self.harness.encode()
        for change in ({"receipt": late, "exit.txt": b"1\n"}, {"exit.txt": b"1\n"},
                       {"receipt": files["receipt"].replace(harness, b"d" * 40)},
                       {"machine.txt": files["machine.txt"].replace(harness, b"d" * 40)},
                       {"machine.txt": files["machine.txt"].replace(b"CPU(s): 8", b"CPU(s): 4")},
                       {"machine.txt": files["machine.txt"].replace(review.NATIVE_SHA.encode(), b"0" * 64)},
                       {"machine.txt": files["machine.txt"].replace(b"c" * 64, b"bad")},
                       {"c17.log": files["c17.log"].replace(review.run.RC10.encode(), b"d" * 40)},
                       {"c17.log": files["c17.log"].replace(b"7.0.0", b"7.1.0")},
                       {"c17.log": files["c17.log"].replace(b"b" * 64, b"bad")},
                       {"verify.log": files["verify.log"].rsplit(b"\n", 2)[0] + b"\n"},
                       {"verify.log": files["verify.log"].replace(b"PASS thread", b"FAIL thread")},
                       {"verify.log": files["verify.log"].replace(b"19.1.1", b"19.1.2")},
                       {"verify.log": files["verify.log"].replace(b"48 decisions", b"47 decisions")},
                       {"verify.log": b"Compatibility run using rustc. No native Rattle verdict.\n" + files["verify.log"]},
                       {"Http11.dll": b"different"}, {"strict.sha256": b"0" * 64 + b"  Http11.dll\n"},
                       {"guest.log": b""}):
            with self.subTest(change=change), patch.dict(files, change), self.assertRaises(ValueError):
                self.check()
