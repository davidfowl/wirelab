"""Exercise the Rattle installer offline, with disposable sources and a fake release."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\nset -eu\n" + text)
    path.chmod(0o755)


class SetupRattle(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        source = root / ".tools/rattle"
        self.compiler = source / "rattle/build/rattle"
        self.antt = source / "rattle/build/cargo/release/antt"
        self.events = root / "events"
        self.events.touch()
        self.asset = root / "asset"
        executable(self.asset, "exit 0\n")
        digest = hashlib.sha256(self.asset.read_bytes()).hexdigest()
        self.cache = root / "scratch/downloads" / ("rattle-" + digest)
        self.release = root / "release"
        self.env = dict(HOME=str(root), PATH=f"{root}/bin:{os.defpath}", GIT_ALLOW_PROTOCOL="file",
                        GIT_CONFIG_NOSYSTEM="1", EVENTS=str(self.events), ASSET=str(self.asset))
        (source / "antt").mkdir(parents=True)
        executable(source / "rattle/bootstrap.sh", """
echo bootstrap >> "$EVENTS"
cd "$(dirname "$0")"
install -D "$ASSET" build/rattle
install -D "$ASSET" build/cargo/release/antt
""")
        executable(source / "rattle/bootstrap/steps.sh", """
build_antt() {
    echo checker >> "$EVENTS"
    install -D "$ASSET" build/cargo/release/antt
}
""")
        executable(source / "rattle/bootstrap/notices.sh", """
cd "$(dirname "$0")/.."
mkdir -p build/notices
echo fixture > build/notices/LICENSE
""")
        git = ["git", "-C", source, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid"]
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"]):
            subprocess.run(git + args, env=self.env, check=True)
        commit = subprocess.check_output(git + ["rev-parse", "HEAD"], env=self.env, text=True).strip()
        self.env["URL"] = ("https://github.com/davidfowl/wirelab/releases/download/"
                           f"rattle-{commit}/rattle-linux-x86_64")
        executable(root / "bin/rustup", "exit 0\n")
        executable(root / "bin/curl", """
echo download >> "$EVENTS"
while (( $# )); do
    case "$1" in
        -o) shift; file=$1 ;;
        --write-out) shift; format=$1 ;;
        https://*) url=$1 ;;
    esac
    shift
done
[[ $url == "$URL" && $format == '%{http_code}' ]]
case "$REPLY" in
    200) cp "$ASSET" "$file" ;;
    delayed) sleep .2; cp "$ASSET" "$file" ;;
    bad) echo wrong > "$file" ;;
    partial) echo truncated > "$file"; echo 200; exit 18 ;;
    failed) echo 000; exit 28 ;;
    404) echo missing > "$file"; echo 404; exit 0 ;;
    *) exit 2 ;;
esac
echo 200
""")
        self.script = root / "repo/scripts/setup-rattle.sh"
        self.script.parent.mkdir(parents=True)
        script = Path(__file__).with_name(self.script.name).read_text()
        for key, value in (("rattle_commit", commit), ("rattle_sha", digest)):
            script, n = re.subn(fr"(?m)^{key}=[0-9a-f]{{{len(value)}}}$", f"{key}={value}", script)
            self.assertEqual(n, 1, key)
        self.script.write_text(script)

    def install(self, reply="200", *flags, success=True):
        result = subprocess.run(["bash", self.script, *flags], cwd=self.script.parents[1],
                                env=dict(self.env, REPLY=reply), capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        if success:
            self.assertEqual(self.compiler.read_bytes(), self.asset.read_bytes())
            for path in (self.compiler, self.antt):
                self.assertTrue(os.access(path, os.X_OK), path)

    def test_release_reuse_and_checker_repair(self):
        self.install("200", "--require-prebuilt")
        self.assertEqual(self.cache.read_bytes(), self.asset.read_bytes())
        self.cache.unlink()
        self.install()
        self.antt.unlink()
        self.install()
        self.assertCountEqual(self.events.read_text().splitlines(), ["download", "checker", "checker"])

    def test_cached_release(self):
        self.install()
        self.compiler.unlink()
        self.install("failed", "--require-prebuilt")
        self.assertCountEqual(self.events.read_text().splitlines(), ["download", "checker"])

    def test_bad_cache(self):
        self.cache.parent.mkdir(parents=True)
        self.cache.write_bytes(b"wrong")
        self.install(success=False)
        self.assertFalse(self.compiler.exists())
        self.assertEqual(self.events.read_text(), "")

    def test_missing_release(self):
        self.install("404", "--require-prebuilt", success=False)
        self.assertFalse(self.compiler.exists())
        self.assertFalse(self.cache.exists())
        self.install("404")
        self.assertCountEqual(self.events.read_text().splitlines(), ["download", "download", "bootstrap"])

    def test_source(self):
        self.install("failed", "--source")
        self.compiler.unlink()
        self.install("failed", "--require-prebuilt")
        self.assertEqual(self.compiler.read_bytes(), self.asset.read_bytes())
        self.assertEqual(self.events.read_text().splitlines(), ["bootstrap"])

    def test_unusable_release(self):
        for reply in ("bad", "partial", "failed"):
            with self.subTest(reply=reply):
                self.events.write_text("")
                self.install(reply, success=False)
                self.assertFalse(self.compiler.exists())
                self.assertFalse(self.cache.exists())
                self.assertIn("download", self.events.read_text())
                self.assertNotIn("bootstrap", self.events.read_text())

    def test_bad_installed_compiler(self):
        executable(self.compiler, "exit 1\n")
        original = self.compiler.read_bytes()
        self.install(success=False)
        self.assertEqual(self.compiler.read_bytes(), original)
        self.assertEqual(self.events.read_text(), "")

    def test_wrong_revision(self):
        self.script.write_text(re.sub(r"(?m)^rattle_commit=.*$", "rattle_commit=" + "0" * 40,
                                      self.script.read_text()))
        self.install(success=False)
        self.assertFalse(self.compiler.exists())
        self.assertEqual(self.events.read_text(), "")

    def test_concurrent_installers(self):
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(self.install, ["delayed", "delayed"]))
        self.assertCountEqual(self.events.read_text().splitlines(), ["download", "checker"])

    def release_build(self):
        self.install("failed", "--source")
        stages = [self.compiler.parent / stage / "rattle" for stage in ("stage4", "stage5")]
        for path in stages:
            path.parent.mkdir()
            path.write_bytes(self.asset.read_bytes())
        return stages

    def test_release_files(self):
        self.release_build()
        self.install("failed", "--prepare-release", self.release)
        files = ["rattle-linux-x86_64", "notices.tar.gz"]
        self.assertCountEqual([p.name for p in self.release.iterdir()], [*files, "SHA256SUMS"])
        self.assertEqual((self.release / files[0]).read_bytes(), self.asset.read_bytes())
        with tarfile.open(self.release / files[1], "r:gz") as archive:
            self.assertCountEqual(archive.getnames(), ["notices", "notices/LICENSE"])
            self.assertEqual(archive.extractfile("notices/LICENSE").read(), b"fixture\n")
        expected = [hashlib.sha256((self.release / f).read_bytes()).hexdigest() + "  " + f for f in files]
        self.assertCountEqual((self.release / "SHA256SUMS").read_text().splitlines(), expected)
        self.assertEqual(self.events.read_text().splitlines(), ["bootstrap"])

    def test_release_requires_both_stage_digests(self):
        for path in [*self.release_build(), self.compiler]:
            with self.subTest(compiler=path):
                path.write_bytes(b"different")
                self.install("failed", "--prepare-release", self.release, success=False)
                self.assertFalse(self.release.exists())
                path.write_bytes(self.asset.read_bytes())


if __name__ == "__main__":
    unittest.main()
