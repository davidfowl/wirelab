"""Check compiler selection, package setup and collection without a VM."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase


class VerifyTests(TestCase):
    def test_guest_stops_on_c17_failure(self):
        script = Path(__file__).with_name("verify.sh").read_text()
        header = script[:script.index("git merge-base")]
        setup = header + script[script.index("compiler="):script.index("# Freeze")]
        self.assertLess(script.index("# Freeze"), script.index("scripts/setup-toolchains.sh"))
        with TemporaryDirectory() as tmp:
            probe = Path(tmp, "scripts/azure/c17.sh")
            probe.parent.mkdir(parents=True)
            probe.write_text('echo "$CC" >&2; exit 19\n')
            run = subprocess.run(["bash", "-c", setup + "exit 0"],
                                 cwd=tmp, env=dict(PATH=os.defpath, RESULTS=tmp), capture_output=True)
            self.assertEqual(run.returncode, 19, run.stderr)
            self.assertEqual(Path(tmp, "c17.log").read_text(), "/usr/bin/clang-19\n")

    def test_candidate_loopback_in_every_mode(self):
        script = Path(__file__).resolve().with_name("c17.sh")
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "src/c/core").mkdir(parents=True)
        (root / "src/c/core/release.sh").write_text("common_cflags= release_cflags= release_ldflags=\n")
        (root / "tools").mkdir()
        (root / "tools/netns.py").write_text(
            'import os, sys\n'
            'assert os.environ["TSAN_OPTIONS"] == "halt_on_error=1"\n'
            'if os.getenv("FAIL") == "namespace": sys.exit(17)\n'
            'os.environ["LOOPBACK"] = "yes"\n'
            'os.execv(sys.argv[1], sys.argv[1:])\n')

        def executable(name, body):
            path = root / name
            path.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
            path.chmod(0o700)
            return str(path)

        executable("src/c/core/archive.sh", "exit 0")
        executable("git", '[[ $1 == rev-parse ]] || { [[ $1 == archive && $2 == "$REVISION" ]]; '
                   'shift 2; tar -cf - "$@"; }')
        (root / "libclang_rt.tsan-x86_64.a").touch()
        executable("dpkg-query", 'echo "$TMPDIR/libclang_rt.tsan-x86_64.a"')
        prefix = executable("sudo", '[[ $1 == -n && $2 == --preserve-env=TSAN_OPTIONS ]]; '
                            'shift 2; echo prefix; exec "$@"')
        # Stand in for compilation. Each binary reports its source, flags and namespace.
        compiler = executable("cc", r"""
[[ $1 == --version ]] && exit 0
mode=release
for arg; do
    case $arg in
        -fsanitize=*) mode=${arg#*=} ;;
        tests/test_*.c) test=${arg##*/} ;;
    esac
done
cat > "${!#}" <<EOF
#!/bin/bash
echo "$test $mode \${LOOPBACK:-no}"
if [[ "$test $mode" == "test_address.c undefined" && \${FAIL:-} == test ]]; then exit 19; fi
EOF
chmod +x "${!#}"
""")
        env = dict(PATH=f"{root}:{os.defpath}", TMPDIR=str(root), CC=compiler, REVISION="b" * 40)

        def check(args, fail, status, expected):
            run = subprocess.run(["bash", script, *args], cwd=root, env=dict(env, FAIL=fail),
                                 text=True, capture_output=True)
            self.assertEqual(run.returncode, status, run.stderr)
            lines = [line for line in run.stdout.splitlines() if line.startswith(("test_", "prefix", "PASS "))]
            self.assertEqual(lines, expected)

        for args in ([], [prefix, "-n", "--preserve-env=TSAN_OPTIONS"]):
            expected = []
            for mode in ("release", "address", "undefined", "thread"):
                expected.append(f"test_quiet.c {mode} no")
                if args:
                    expected.append("prefix")
                if mode == "release":
                    check(args, "namespace", 17, expected)
                expected.append(f"test_address.c {mode} yes")
                if mode == "undefined":
                    check(args, "test", 19, expected)
                expected.append(f"PASS {mode}")
            check(args, "", 0, expected)

    def test_blood_mirror(self):
        script = Path(__file__).with_name("verify.sh").read_text()
        # Only the root block after runuser, before the machine report.
        start = script.index("\nsource env.sh\n") + len("\nsource env.sh\n")
        setup = script[start:script.index("\n{\n  git rev-parse HEAD")]
        self.assertEqual(script.count("blood pkg fetch"), 1)
        self.assertIn("blood pkg fetch", setup)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = dict(HOME=tmp, PATH=os.defpath, XDG_CACHE_HOME=tmp, GIT_CONFIG_NOSYSTEM="1",
                       GIT_ALLOW_PROTOCOL="file")
            mirror = root / "blood/pkgs/git/fixture.git"
            subprocess.run(["git", "init", "-q", "--bare", mirror], env=env, check=True)
            git = ["git", "-C", mirror]
            tree = subprocess.check_output(git + ["mktree"], input="", env=env, text=True).strip()
            identity = ["-c", "user.name=Fixture", "-c", "user.email=a@b.invalid"]
            commit = subprocess.check_output(git + identity + ["commit-tree", tree, "-m", "fixture"],
                                             env=env, text=True).strip()
            lock = root / "comparison/blood-http/package.lock"
            lock.parent.mkdir(parents=True)
            stub = 'blood() { [[ $* == "pkg fetch" && -f package.lock ]]; }\n'
            for other_owner, pin in (("0", commit), ("1", commit), ("0", "0" * 40)):
                with self.subTest(other_owner=other_owner, pin=pin):
                    lock.write_text(f'commit: "{pin}"\n')
                    run = subprocess.run(["bash", "-euc", stub + setup], cwd=tmp, capture_output=True,
                                         env=dict(env, GIT_TEST_ASSUME_DIFFERENT_OWNER=other_owner), text=True)
                    if other_owner == "0" and pin == commit:
                        self.assertEqual(run.returncode, 0, run.stderr)
                    else:
                        self.assertNotEqual(run.returncode, 0)
                        self.assertIn(f"Cannot read locked Blood commit {pin}", run.stderr)

    def test_save_strict_library(self):
        script = Path(__file__).with_name("verify.sh").read_text()
        compiler = script[script.index("compiler="):script.index('CC="$compiler"')]
        finish = compiler + script[script.index("\nstatus=0\n"):]
        for status, built in ((0, True), (0, False), (17, True), (17, False)):
            with self.subTest(status=status, built=built), TemporaryDirectory() as tmp:
                root = Path(tmp)
                results = root / "results"
                results.mkdir()
                native = root / "verify.sh"
                native.write_text('#!/bin/sh\ntest "$1" = native && test "$CC" = /usr/bin/clang-19 || exit 40\n'
                                  f'exit {status}\n')
                native.chmod(0o700)
                if built:
                    dll = root / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
                    dll.parent.mkdir(parents=True)
                    dll.write_bytes(b"strict build")
                run = subprocess.run(["bash", "-euc", finish], env=dict(PATH=os.defpath, RESULTS=str(results)),
                                     cwd=tmp, text=True, capture_output=True)
                self.assertEqual(run.returncode, status if built or status else 1, run.stderr)
                self.assertEqual((results / "exit.txt").read_text(), f"{status}\n")
                self.assertEqual((results / "Http11.dll").exists(), built)
                self.assertEqual((results / "strict.sha256").exists(), built)
                if built:
                    self.assertEqual((results / "Http11.dll").read_bytes(), b"strict build")
                    subprocess.run(["sha256sum", "--check", "--status", "strict.sha256"], cwd=results, check=True)
