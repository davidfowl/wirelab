"""Exercise timing evidence binding without claiming a real service trial."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from .. import trial
from . import witness
from .test_witness import fixture, SECOND


class TimingReceipt(TestCase):
    def setUp(self):
        self.results = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.results / "trial"
        self.root.mkdir()
        self.revision = "f" * 40
        plan, self.rows = fixture()
        plan.update(server="C#", rate=100, split_driver=True, collect_outcomes=True,
                    candidate={"synthetic": True}, nginx="a" * 64, template="b" * 64,
                    app={"Probe.dll": "c" * 64, "Http11.dll": "d" * 64})
        path = self.root / "plan.json"
        path.write_text(json.dumps(plan))
        _, digest = trial.read_plan(path)
        self.record = dict(harness=self.revision, count=len(self.rows), plan_sha256=digest,
                           pair_start_ns=self.rows[0][3], pair_end_ns=self.rows[-1][1],
                           pair_exit=0, observer_cpu_ns=100)
        self.status = dict(responder_exit=0)
        self.transport = dict(harness=self.revision, host_exit=0, driver_exit=0)
        self.summary = dict(plan_sha256=digest, opening=dict(driver_tail_ns=600 * SECOND),
                            recovery=dict(observed_ns=601 * SECOND))

    def audit(self):
        with (self.results / "witness.jsonl").open("w") as stream:
            for item in [*self.rows, self.record]:
                print(json.dumps(item), file=stream)
        digest = sha256((self.results / "witness.jsonl").read_bytes()).hexdigest()
        (self.results / "witness-exit.json").write_text(json.dumps({"sha256": digest} | self.status))
        (self.results / "transport.json").write_text(json.dumps(self.transport))
        with (self.root / "traffic.jsonl").open("w") as stream:
            print(json.dumps(dict(plan_sha256=self.record["plan_sha256"])), file=stream)
            print(json.dumps(self.summary), file=stream)
        return witness.audit(self.results, self.revision)

    def test_trial_and_bookends(self):
        self.assertTrue(self.audit()["covered"])
        for obj, change in (
            (self.record, dict(count=len(self.rows) - 1)),
            (self.record, dict(plan_sha256="e" * 64)),
            (self.record, dict(pair_start_ns=self.rows[0][3] - 1)),
            (self.record, dict(pair_end_ns=self.rows[-1][1] + 1)),
            (self.transport, dict(harness="a" * 40)),
            (self.status, dict(responder_exit=255)),
            (self.status, dict(sha256="e" * 64)),
            (self.transport, dict(host_exit=1)),
            (self.transport, dict(driver_exit=255)),
            (self.summary, dict(plan_sha256="d" * 64)),
            (self.summary["opening"], dict(driver_tail_ns=602 * SECOND)),
            (self.summary["recovery"], dict(expired_ns=606 * SECOND)),
        ):
            with self.subTest(change=change), patch.dict(obj, change), self.assertRaises(ValueError):
                self.audit()

    def test_gap_is_inconclusive_even_on_successful_transport(self):
        self.rows[100][2] += 1
        report = self.audit()
        self.assertFalse(report["covered"])
        self.assertEqual(report["worst"]["slack_ns"], -1)

    def test_sequence_checks_in_both_directions(self):
        with self.assertRaisesRegex(ValueError, "request"):
            witness.respond(BytesIO(b"0\n0\n"), BytesIO())
        with self.assertRaisesRegex(ValueError, "response"):
            witness.probe(BytesIO(b'{"seq":0,"stamp_ns":9}\n'), BytesIO(), None, 1)
