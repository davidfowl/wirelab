"""Synthetic load archives and GNU time records. No VM or SSH connection."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.azure.pair import DRIVER
from . import transport
from .test_witness import fixture

PREAMBLE = b"7.0.0-1020-azure\n4\nPython 3.12.3\n"
TIMES = b"real 604.04\nuser 1.29\nsys 0.00\n"


class Timing(TestCase):
    def test_exact_centiseconds(self):
        expected = dict(real_cs=60404, user_cs=129, sys_cs=0, cpu_cs=129)
        self.assertEqual(transport.timing(TIMES), expected)
        self.assertEqual(transport.timing(PREAMBLE + TIMES, remote=True), expected)
        self.assertEqual(transport.timing(PREAMBLE + b"diagnostic\n" + TIMES, remote=True), expected)
        self.assertEqual(transport.timing(TIMES.replace(b"0.00", b"0.74"))["cpu_cs"], 203)

    def test_missing_ambiguous_and_malformed_fields(self):
        for bad in (b"", TIMES * 2, TIMES + b"user 1.29\n", TIMES.split(b"sys")[0],
                    TIMES.replace(b"user", b"user 1.29\nextra\nuser"),
                    *(TIMES.replace(b"1.29", n) for n in (b"-1.29", b"nan", b"1.2", b"1.291", b"1,29"))):
            for remote in (False, True):
                with self.subTest(remote=remote, bad=bad), self.assertRaises(ValueError):
                    transport.timing((PREAMBLE if remote else b"") + bad, remote=remote)
        for prefix in (b"", PREAMBLE.replace(b"\n4\n", b"\n8\n"), PREAMBLE.replace(b"Python", b"Other")):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                transport.timing(prefix + TIMES, remote=True)


class Transport(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "results.tgz"
        self.harness = h = "e" * 40
        self.expected = dict(server="C#", nginx="a" * 64, template="b" * 64,
                             app={"Probe.dll": "c" * 64, "Http11.dll": "d" * 64},
                             candidate=dict(archive_sha256="f" * 64, route_args=[], outcome_args=["--outcomes"]))
        self.plan, _ = fixture()
        self.plan.update(deepcopy(self.expected), rate=100, split_driver=True, collect_outcomes=True, counter_sha256="a" * 64)
        self.files = {
            "receipt": f"load {h} {h} 1\n".encode(),
            "machine.txt": f"azure-load\n{h}\nrate=100 drift_ppb=1 error_ns=1\nload_witness=0\n".encode(),
            "load-hosts.json": json.dumps(dict(harness=h, origin="Standard_D4s_v7", driver="Standard_D4s_v7")).encode(),
            "transport.json": json.dumps(dict(harness=h, driver=DRIVER, loopback_port=32123,
                                              host_exit=1, driver_exit=0)).encode(),
            "ssh.time": b"real 605.04\nuser 3.08\nsys 1.96\n",
            "driver.stderr": PREAMBLE + TIMES,
        }

    def audit(self, duplicate=None, digest=None, *, revision=None):
        self.files["trial/plan.json"] = json.dumps(self.plan).encode()
        with tarfile.open(self.path, "w:gz") as archive:
            for name, data in self.files.items():
                entry = tarfile.TarInfo("./" + name)
                entry.size = len(data)
                archive.addfile(entry, BytesIO(data))
                if name == duplicate:
                    archive.addfile(entry, BytesIO(data))
        return transport.audit(self.path, digest or sha256(self.path.read_bytes()).hexdigest(),
                               self.harness, self.expected, revision=revision)

    def explicit(self):
        revision = "a" * 40
        self.expected["candidate"]["revision"] = self.plan["candidate"]["revision"] = revision
        self.files["receipt"] = f"load {self.harness} {revision} 1\n".encode()
        pins = f"{revision}\n{'f' * 64}  /srv/wirelab/LOAD_ZIP.zip\n".encode()
        self.files["machine.txt"] = self.files["machine.txt"].replace(b"rate=", pins + b"rate=")
        return revision

    def test_explicit_archive_and_harness(self):
        revision = self.explicit()
        report = self.audit(revision=revision)
        self.assertEqual((report["harness"], report["revision"], report["guest_exit"]),
                         (self.harness, revision, 1))
        self.assertEqual(report["archive_sha256"], "f" * 64)
        with self.assertRaises(ValueError):
            self.audit()
        for bad in (self.harness, revision[:8], "", "b" * 40):
            with self.subTest(revision=bad), self.assertRaises(ValueError):
                self.audit(revision=bad)
        for change in (dict(revision="b" * 40), dict(archive_sha256="b" * 64)):
            with patch.dict(self.plan["candidate"], change), self.assertRaises(ValueError):
                self.audit(revision=revision)
        for key in ("revision", "archive_sha256"):
            with (patch.dict(self.plan["candidate"]), patch.dict(self.expected["candidate"]),
                  self.assertRaises(ValueError)):
                del self.plan["candidate"][key], self.expected["candidate"][key]
                self.audit(revision=revision)

    def test_explicit_receipt_and_machine_pins(self):
        revision = self.explicit()
        for bad in (f"load {revision} {self.harness}", f"load {self.harness} {self.harness}"):
            with patch.dict(self.files, receipt=f"{bad} 1\n".encode()), self.assertRaises(ValueError):
                self.audit(revision=revision)
        machine = self.files["machine.txt"]
        source = revision.encode()
        digest = b"f" * 64
        for old, new in ((source, b""), (source, b"prefix=" + source), (source, source + b"\n" + source),
                         (digest, b"0" * 64), (digest, b"x" + digest), (b"LOAD_ZIP.zip", b"RC10_ZIP.zip"),
                         (b"/srv/wirelab/", b"/tmp/")):
            with (self.subTest(new=new), patch.dict(self.files, {"machine.txt": machine.replace(old, new)}),
                  self.assertRaises(ValueError)):
                self.audit(revision=revision)

    def test_cli_selects_from_reviewed_records(self):
        args = ["results.tgz", "b" * 64, self.harness, "load.zip"]
        for pin in (None, transport.RC10, "a" * 40):
            revision = pin or transport.RC10
            with (self.subTest(revision=pin), patch.object(transport.archive, "selected") as selected,
                  patch.object(transport, "audit", return_value={}) as audit, patch("builtins.print")):
                transport.main(args + (["--revision", pin] if pin else []))
                selected.assert_called_once_with(Path("evidence/server_build") / revision[:8], Path("load.zip"),
                                                 revision, "dotnet", "left",
                                                 probe_revision=transport.WRITER if revision == transport.RC10 else None)
                audit.assert_called_once_with(Path("results.tgz"), args[1], self.harness,
                                              selected.return_value, revision=pin)

    def test_keep_original_result_and_separate_stress(self):
        for rate in (100, 200, 400):
            self.plan["rate"] = rate
            if rate == 400:
                self.plan["stress"] = True
            machine = self.files["machine.txt"].replace(b"rate=100", f"rate={rate}".encode())
            with self.subTest(rate=rate), patch.dict(self.files, {"machine.txt": machine}):
                report = self.audit()
                self.assertEqual(report["guest_exit"], 1)
                self.assertIs(report["stress"], rate == 400)
                self.assertEqual(report["forwarding_ssh"]["cpu_cs"], 504)
                self.assertEqual(report["driver"]["cpu_cs"], 129)
                self.assertNotIn("witness", report)

    def test_missing_timings_or_mismatched_schedule(self):
        for key in ("ssh.time", "driver.stderr"):
            with self.subTest(key=key), patch.dict(self.files), self.assertRaises(ValueError):
                del self.files[key]
                self.audit()
        with patch.dict(self.plan, rate=200), self.assertRaises(ValueError):
            self.audit()
        with patch.dict(self.plan, rate=400), self.assertRaises(ValueError):
            self.audit()

    def test_wrong_archive_host_or_candidate(self):
        with self.assertRaises(ValueError):
            self.audit(digest="0" * 64)
        for name in ("ssh.time", "load-hosts.json", "trial/plan.json"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.audit(duplicate=name)
        for role in ("origin", "driver"):
            hosts = json.loads(self.files["load-hosts.json"])
            hosts[role] = "Standard_D4s_v5"
            with self.subTest(role=role), patch.dict(self.files, {"load-hosts.json": json.dumps(hosts).encode()}), \
                 self.assertRaises(ValueError):
                self.audit()
        with patch.dict(self.plan, nginx="0" * 64), self.assertRaises(ValueError):
            self.audit()

    def test_witness_is_separate_and_bound_to_the_same_plan(self):
        footer = dict(harness=self.harness, observer_cpu_ns=7, pair_exit=1,
                      plan_sha256=sha256(json.dumps(self.plan).encode()).hexdigest())
        self.files.update({
            "machine.txt": self.files["machine.txt"].replace(b"witness=0", b"witness=1"),
            "witness-ssh.time": TIMES.replace(b"1.29", b"0.02"),
            "witness.stderr": PREAMBLE + TIMES.replace(b"1.29", b"0.13"),
        })

        def bind():
            stream = b"[0,1,2,3]\n" + json.dumps(footer).encode() + b"\n"
            self.files["witness.jsonl"] = stream
            end = dict(sha256=sha256(stream).hexdigest(), responder_exit=0)
            self.files["witness-exit.json"] = json.dumps(end).encode()

        bind()
        report = self.audit()
        self.assertEqual(report["forwarding_ssh"]["cpu_cs"], 504)
        self.assertEqual(report["witness"]["ssh"]["cpu_cs"], 2)
        self.assertEqual(report["witness"]["responder"]["cpu_cs"], 13)
        self.assertEqual(report["witness"]["observer_cpu_ns"], 7)
        for key in transport.WITNESS:
            with self.subTest(key=key), patch.dict(self.files), self.assertRaises(ValueError):
                del self.files[key]
                self.audit()
        with patch.dict(self.files), self.assertRaises(ValueError):
            self.files["witness.jsonl"] += b" "
            self.audit()
        for change in (dict(harness="a" * 40), dict(plan_sha256="a" * 64), dict(pair_exit=0)):
            with self.subTest(change=change), patch.dict(footer, change), self.assertRaises(ValueError):
                bind()
                self.audit()

        # The pair process reports incomplete transport on SSH failure,
        # even when the host already reported a workload miss.
        transport_record = json.loads(self.files["transport.json"])
        self.files["transport.json"] = json.dumps(transport_record | dict(driver_exit=17)).encode()
        bind()
        with self.assertRaises(ValueError):
            self.audit()
        footer["pair_exit"] = 2
        bind()
        report = self.audit()
        self.assertEqual((report["host_exit"], report["driver_exit"], report["pair_exit"]), (1, 17, 2))

    def test_no_stderr_echo_or_exit_reinterpretation(self):
        self.files["driver.stderr"] = PREAMBLE + b"unrelated diagnostic\n" + TIMES
        for code in (0, -9, 255):
            record = json.loads(self.files["transport.json"])
            record["driver_exit"] = code
            self.files["transport.json"] = json.dumps(record).encode()
            report = self.audit()
            self.assertNotIn("diagnostic", json.dumps(report))
            self.assertEqual(report["driver_exit"], code)
            self.assertEqual(report["guest_exit"], 1)
