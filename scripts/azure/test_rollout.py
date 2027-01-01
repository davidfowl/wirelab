"""Exercise the Azure guest's rollout branches using ordinary directories and command stubs."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

SCRIPT = Path(__file__).with_name("rollout.sh").read_text()
STUB = """
cat() { echo 0-3; }
prlimit() {
    echo "$DOTNET_PROCESSOR_COUNT $DOTNET_GCHeapHardLimit $*" >> "$RESULTS/commands"
    echo trace
    return "$LIVE"
}
python3() {
    echo "$*" >> "$RESULTS/commands"
    if [[ $* == *--replay* ]]; then
        echo "$TRACE"
        return "$REPLAY"
    fi
}
"""


class RolloutTests(TestCase):
    def guest(self, workload="", *, expected=0, **changes):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = dict(RESULTS=tmp.name, NGINX="proxy", LIVE="0", REPLAY="0", TRACE="trace")
        if workload:
            env["WORKLOAD"] = workload
        if workload == "rc11":
            env.update(RC10_ZIP="rc10", RC11_ZIP="rc11")
        else:
            env.update(RC9_ZIP="rc9", RC10_ZIP="writer")
        script = STUB + SCRIPT.replace("/sys/fs/cgroup", "$RESULTS")
        env.update(changes)
        result = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        if expected == 2 and not (root / "commands").exists():
            return ""
        self.assertEqual((root / "exit.txt").read_text().strip(), env["LIVE"])
        commands = (root / "commands").read_text()
        nofile = 2048 if workload == "backlog" else 512
        self.assertIn(f"4 0x6000000 --nofile={nofile}:{nofile} python3 -B tools/netns.py", commands)
        groups = ("before", "candidate", "after")
        if workload == "nginx":
            groups = ("a1", "b1", "b2", "a2")
        elif workload in ("download", "backlog"):
            groups = ("promotion-0", "promotion-1", "rollback-0", "rollback-1")
        self.assertEqual({p.name for p in root.glob("wirelab-*")}, {"wirelab-" + group for group in groups})
        for group in root.glob("wirelab-*"):
            for name, value in (("cpu.max", "400000 100000"), ("memory.max", "536870912"), ("memory.swap.max", "0")):
                self.assertEqual((group / name).read_text().strip(), value)
        return commands

    def test_paced_pairs(self):
        self.assertIn("b9923a21.rollout.run proxy rc9 writer", self.guest())
        self.assertIn("--rss-rollup", self.guest(RSS_ROLLUP="1"))
        rc11 = self.guest("rc11")
        self.assertIn("d994cb7c.rollout.run proxy rc10 rc11", rc11)
        self.assertTrue(rc11.rstrip().endswith(" rc11"))
        self.assertIn("b9923a21.rollout.supervised proxy rc9 writer", self.guest("supervised"))
        self.assertNotIn("\n-B - ", self.guest("rc11", LIVE="1", expected=1))

    def test_reject_conflicts_before_setup(self):
        for workload in ("rc11", "supervised", "nginx", "download", "backlog"):
            self.assertEqual(self.guest(workload, RSS_ROLLUP="1", expected=2), "")
        self.assertEqual(self.guest("unknown", expected=2), "")

    def test_handoff_replay(self):
        for workload in ("download", "backlog"):
            commands = self.guest(workload)
            self.assertIn(f"rollout.{workload} --hosted", commands)
            self.assertIn("rc9 writer proxy", commands)
            self.assertIn(f"rollout.{workload} --hosted --replay", commands)
            self.guest(workload, TRACE="different", expected=1)
            self.guest(workload, REPLAY="1", expected=1)

    def test_nginx_order_and_early_failure(self):
        commands = self.guest("nginx")
        self.assertLess(commands.index("nginx.run check writer proxy"), commands.index("nginx.run compare writer proxy"))
        self.assertLess(commands.index("--group-prefix"), commands.index("nginx.report --hosted"))
        self.assertNotIn("nginx.run compare", self.guest("nginx", LIVE="1", expected=1))
