"""Check the rollout guest's archive selection and receipt without installing tools."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

SCRIPT = Path(__file__).with_name("guest.sh").read_text()
# Run just the input checks and final dispatch in an isolated fixture.
CHECKS = SCRIPT[SCRIPT.index("rc9="):SCRIPT.index("\napt-get", SCRIPT.index("rc9="))]
DISPATCH = SCRIPT[SCRIPT.index("records=("):]
PAIR = ("d994cb7ca370ceeabe4c288828105b030e11af51", "d51511ae8699eb29d245fb567d4023be4c765568")
WORKLOADS = ("rc12", "managed-rc12", "queue-rc12")


class GuestPair(TestCase):
    def guest(self, workload, wrong_archive=None, wrong_proxy=None):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stub = root / "scripts/azure/rollout.sh"
            stub.parent.mkdir(parents=True)
            stub.write_text("echo dispatched\n")
            machine = root / "machine.txt"
            machine.write_text("tools\n")
            env = dict(MODE="rollout", WORKLOAD=workload, RESULTS=tmp, NGINX="nginx")
            (root / "nginx").write_bytes(b"proxy")
            proxy = sha256(b"proxy").hexdigest()
            expected = ["tools", *PAIR, f"{proxy}  nginx"]
            for number, revision in enumerate(PAIR, 11):
                records = root / "evidence/server_build" / revision[:8]
                (records / "interop").mkdir(parents=True)
                (records / "load").mkdir()
                (records / "load/dotnet.json").write_text('{"revision":"' + revision + '"}')
                name = f"rc{number}.zip"
                env[f"RC{number}_ZIP"] = name
                digest = sha256(revision.encode()).hexdigest()
                (root / name).write_text("wrong" if wrong_archive == number else revision)
                (records / "archives.csv").write_text(f"load-dotnet.zip,1,2,40,{digest}\n")
                pin = "0" * 64 if wrong_proxy == number else proxy
                (records / "interop/SHA256SUMS").write_text(f"{pin}  peers/nginx/objs/nginx\n")
                expected.append(f"{digest}  {name}")

            run = subprocess.run(["bash", "-eo", "pipefail", "-uc", CHECKS + "\n" + DISPATCH],
                                 cwd=root, env=env, capture_output=True, text=True)
            if wrong_archive or wrong_proxy:
                self.assertNotEqual(run.returncode, 0)
                self.assertNotIn("dispatched", run.stdout)
                self.assertEqual(machine.read_text(), "tools\n")
            else:
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout, "dispatched\n")
                self.assertEqual(machine.read_text().splitlines(), expected)

    def test_rc11_then_rc12(self):
        for workload in WORKLOADS:
            with self.subTest(workload=workload):
                self.guest(workload)

    def test_either_mismatch_stops_before_rollout(self):
        for workload in WORKLOADS:
            for number in (11, 12):
                with self.subTest(workload=workload, archive=number):
                    self.guest(workload, wrong_archive=number)
                with self.subTest(workload=workload, proxy=number):
                    self.guest(workload, wrong_proxy=number)
