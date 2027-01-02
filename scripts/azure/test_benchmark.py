"""Exercise guest dispatch with stand-ins for all builders and traffic drivers."""
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

SCRIPT = Path(__file__).resolve().with_name("benchmark.sh")


class BenchmarkTests(TestCase):
    def guest(self, workload, hours="", status=0, **options):
        root = Path(self.enterContext(TemporaryDirectory()))
        for directory in ("scripts/azure", "scripts/ci", "src/rattle/bazel-bin",
                          "bench/soak/blood", "bench/soak/peers/go", "results"):
            (root / directory).mkdir(parents=True)
        (root / "scripts/azure/tools.sh").write_text(r"""
echo "tools ${1:-basic}" >> "$TMPDIR/commands"
bazel() {
    [[ $1 == build && $2 == --lockfile_mode=error ]]
    file=bazel-bin/${3#:}
    echo native > "$file"
    chmod +x "$file"
    if [[ ${VERDICT:-} == missing ]]; then return; fi
    echo "${VERDICT:-native}" > "$file.verdict"
}
timeout() { [[ $1 == 20m ]]; shift; "$@"; }
python3() {
    echo "$* arena=${MALLOC_ARENA_MAX:-} size=${SIZE:-} case=${CASE:-}" >> "$TMPDIR/commands"
    case "$*" in
        *bench.soak.hour*|*bench.soak.nightly*)
            echo partial > "$5"
            return "${TRAFFIC_EXIT:-0}" ;;
        *) echo "$*" ;;
    esac
}
ulimit() { :; }
mountpoint() { [[ $* == '-q /sys/kernel/tracing' ]]; }
""")
        for name in ("bash", "chmod", "cmp", "grep", "mktemp", "awk", "uname"):
            (root / name).symlink_to(which(name))
        for name in ("apt-get", "dotnet", "go", "node", "git", "rustc", "blood", "sha256sum",
                     "scripts/ci/benchmark.sh"):
            stub = root / name
            stub.write_text('#!/bin/sh\necho "$0 $*" >> "$TMPDIR/commands"\n')
            stub.chmod(0o700)
        run = subprocess.run(["bash", SCRIPT], cwd=root, capture_output=True, text=True,
                             env=dict(PATH=str(root), RESULTS=str(root / "results"),
                                      TMPDIR=str(root), WORKLOAD=workload, HOURS=hours, **options))
        self.assertEqual(run.returncode, status, run.stderr)
        return root

    def test_one_server_per_dispatch(self):
        for workload, server in (("nightly-csharp", "C#"), ("nightly-blood", "Blood"),
                                 ("soak-csharp", "C#"), ("soak-aot", "C# AOT"),
                                 ("soak-blood", "Blood"), ("soak-rattle", "Rattle"),
                                 ("soak-kestrel", "Kestrel"), ("soak-go", "Go")):
            with self.subTest(workload=workload):
                nightly = workload.startswith("nightly-")
                root = self.guest(workload, "" if nightly else "4")
                commands = (root / "commands").read_text()
                driver = "nightly" if nightly else "hour"
                args = "" if nightly else " --periods 480"
                arena = "1" if workload == "soak-blood" else ""
                self.assertEqual(commands.count("-u -m bench.soak."), 1)
                self.assertIn(f"bench.soak.{driver} {server} {root}/results/periods.csv{args} arena={arena} ", commands)
                self.assertEqual("dotnet publish" in commands, workload == "soak-aot")
                self.assertEqual("tools rattle" in commands, workload == "soak-rattle")

    def test_invalid_plan_stops_before_install(self):
        for workload, hours in (("unknown", ""), ("soak-rattle", "2"), ("nightly-blood", "5")):
            self.assertFalse((self.guest(workload, hours, 2) / "commands").exists())

    def test_failure_preserves_completed_periods(self):
        root = self.guest("soak-blood", "5", 17, TRAFFIC_EXIT="17")
        self.assertIn("--periods 600", (root / "commands").read_text())
        self.assertEqual((root / "results/periods.csv").read_text(), "partial\n")

    def test_require_native_verdict(self):
        for verdict, status in (("different", 1), ("missing", 2)):
            root = self.guest("soak-rattle", "1", status, VERDICT=verdict)
            self.assertFalse((root / "results/periods.csv").exists())

    def test_comparison_cases(self):
        for workload, names in (("compare", {"warm-small", "warm-large", "cold"}),
                                ("sendfile", {"warm-medium", "warm-large"}),
                                ("collect", {"warm-small", "warm-large"})):
            results = self.guest(workload) / "results"
            self.assertEqual({f.stem for f in results.glob("*.csv")}, names)
            self.assertIn("bench.scale.summary", (results / "summary.md").read_text())
            large = (results / "warm-large.csv").read_text()
            self.assertIn("--trials 3" if workload == "collect" else "--trials 5", large)
            self.assertEqual("--server nginx copy" in large, workload == "sendfile")
            self.assertIn(f"--details {results}/warm-large.jsonl", large)
            self.assertIn(f"--json {results}/summary.json", (results / "summary.md").read_text())

    def test_collection_keeps_its_slowed_runs_apart(self):
        root = self.guest("collect")
        commands = (root / "commands").read_text()
        self.assertEqual(commands.count("-m bench.scale.collect "), 2)
        for name in ("small", "large"):
            self.assertIn(f"--out {root}/results/collect-{name} ", commands)

    def test_both_profiles_for_each_case(self):
        commands = (self.guest("profile") / "commands").read_text()
        self.assertEqual(commands.count("bench.scale.profile native"), 3)
        self.assertEqual(commands.count("bench.scale.profile rustc"), 3)
        self.assertEqual(commands.count("size=3 case=browser"), 2)
        self.assertEqual(commands.count("size=1048576"), 2)
