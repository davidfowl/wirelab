"""Exercise the Azure guest's rollout branches using ordinary directories and command stubs."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

SCRIPT = Path(__file__).with_name("rollout.sh").read_text()
RC12_SERVICES = ("managed-rc12", "queue-rc12")
SERVICES = ("units", "managed", "queue", *RC12_SERVICES)
STUB = """
export ROLLOUT_PID=$BASHPID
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
SERVICE_GUEST = """
[[ $BASHPID == "$ROLLOUT_PID" && $# == 1 ]] || exit 99
echo "$0 $1 ${RC11_ZIP:-$RC9_ZIP} ${RC12_ZIP:-$RC10_ZIP} $NGINX" >> "$RESULTS/commands"
exit "$LIVE"
"""


class RolloutTests(TestCase):
    def guest(self, workload="", *, expected=0, **changes):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = dict(RESULTS=tmp.name, NGINX="proxy", LIVE="0", REPLAY="0", TRACE="trace")
        if workload:
            env["WORKLOAD"] = workload
        if workload == "rc12" or workload in RC12_SERVICES:
            env.update(RC11_ZIP="rc11", RC12_ZIP="rc12")
        elif workload == "rc11":
            env.update(RC10_ZIP="rc10", RC11_ZIP="rc11")
        else:
            env.update(RC9_ZIP="rc9", RC10_ZIP="writer")
        script = STUB + SCRIPT.replace("/sys/fs/cgroup", "$RESULTS")
        env.update(changes)
        # Even an unexpected dispatch can only find the stub in this checkout.
        guest = root / "scripts/origin/guest.sh"
        guest.parent.mkdir(parents=True)
        guest.write_text(SERVICE_GUEST)
        result = subprocess.run(["bash", "-c", script], cwd=root, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        if workload in SERVICES or expected == 2:
            self.assertFalse((root / "cgroup.subtree_control").exists())
            self.assertFalse(list(root.glob("wirelab-*")))
        if expected == 2:
            self.assertFalse((root / "commands").exists())
            return ""
        if workload in SERVICES:
            self.assertEqual((root / "machine.txt").read_text(), f"workload={workload}\n")
            return (root / "commands").read_text()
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
        rc12 = self.guest("rc12")
        self.assertIn("d51511ae.rollout.run proxy rc11 rc12", rc12)
        self.assertTrue(rc12.rstrip().endswith(" rc12"))
        self.assertNotIn("\n-B - ", self.guest("rc12", LIVE="1", expected=1))
        rc11 = self.guest("rc11")
        self.assertIn("d994cb7c.rollout.run proxy rc10 rc11", rc11)
        self.assertTrue(rc11.rstrip().endswith(" rc11"))
        self.assertIn("b9923a21.rollout.supervised proxy rc9 writer", self.guest("supervised"))
        self.assertNotIn("\n-B - ", self.guest("rc11", LIVE="1", expected=1))

    def test_reject_conflicts_before_setup(self):
        for workload in ("rc11", "rc12", "supervised", "nginx", "download", "backlog", *SERVICES):
            self.assertEqual(self.guest(workload, RSS_ROLLUP="1", expected=2), "")
        self.assertEqual(self.guest("unknown", expected=2), "")

    def test_service_guest_owns_the_run_and_exit_status(self):
        for workload in SERVICES:
            for status in (0, 17):
                with self.subTest(workload=workload, status=status):
                    commands = self.guest(workload, LIVE=str(status), expected=status)
                    pair = "rc11 rc12" if workload in RC12_SERVICES else "rc9 writer"
                    self.assertEqual(commands, f"scripts/origin/guest.sh {workload} {pair} proxy\n")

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
