"""Exercise timing evidence binding without claiming a real service trial."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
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

    def audit(self, **options):
        with (self.results / "witness.jsonl").open("w") as stream:
            for item in [*self.rows, self.record]:
                print(json.dumps(item), file=stream)
        digest = sha256((self.results / "witness.jsonl").read_bytes()).hexdigest()
        (self.results / "witness-exit.json").write_text(json.dumps({"sha256": digest} | self.status))
        (self.results / "transport.json").write_text(json.dumps(self.transport))
        with (self.root / "traffic.jsonl").open("w") as stream:
            print(json.dumps(dict(plan_sha256=self.record["plan_sha256"])), file=stream)
            print(json.dumps(self.summary), file=stream)
        return witness.audit(self.results, self.revision, **options)

    def add_clocks(self):
        def sample(role, phase, start):
            return dict(role=role, phase=phase, source="tsc", resolution_ns=1, synchronized=True,
                        monotonic_before_ns=start, monotonic_after_ns=start + 2,
                        raw_ns=start + 51, ptp_ns=start + 10**18)

        self.record["clocks"] = {
            role: [sample(role, "before", first - 2), sample(role, "after", last)]
            for role, first, last in (("origin", self.rows[0][1], self.rows[-1][3]),
                                      ("driver", self.rows[0][2], self.rows[-1][2]))
        }
        return self.record["clocks"]

    def test_legacy_receipt_cannot_supply_required_clocks(self):
        self.assertEqual(self.audit()["clock_gaps"], ["not recorded"])
        with self.assertRaises(ValueError):
            self.audit(require_clocks=True)
        for invalid in (None, {}, {"driver": []}):
            with self.subTest(clocks=invalid), patch.dict(self.record, clocks=invalid), \
                 self.assertRaises(ValueError):
                self.audit()

    def test_each_clock_must_bracket_its_own_probes(self):
        clocks = self.add_clocks()
        self.assertEqual(self.audit(require_clocks=True)["clock_gaps"], [])
        for role in ("origin", "driver"):
            before, after = clocks[role]
            for target, change in (
                (clocks, {role: [before]}),
                (before, dict(role="driver" if role == "origin" else "origin")),
                (after, dict(phase="before")),
                (before, dict(monotonic_after_ns=before["monotonic_after_ns"] + 1)),
                (after, dict(monotonic_before_ns=after["monotonic_before_ns"] - 1)),
                (before, dict(monotonic_after_ns=before["monotonic_before_ns"] - 1)),
                (after, dict(raw_ns=before["raw_ns"] - 1)),
                (after, dict(ptp_ns=before["ptp_ns"] - 1)),
            ):
                with self.subTest(role=role, change=change), patch.dict(target, change), \
                     self.assertRaises(ValueError):
                    self.audit()  # Legacy compatibility must never bypass a present record.

    def test_modified_clock_record_no_longer_matches_receipt(self):
        clocks = self.add_clocks()
        self.audit()
        self.status = json.loads((self.results / "witness-exit.json").read_bytes())
        clocks["driver"][1]["raw_ns"] += 1
        with self.assertRaisesRegex(ValueError, "different stream"):
            self.audit()

    def test_clock_gaps_are_distinct_from_probe_coverage(self):
        clocks = self.add_clocks()
        for role, (_, after) in clocks.items():
            for change in (dict(source="hyperv_clocksource_tsc_page"), dict(source=None),
                           dict(resolution_ns=2), dict(synchronized=False), dict(synchronized=None),
                           dict(raw_ns=None), dict(ptp_ns=None)):
                with self.subTest(role=role, change=change), patch.dict(after, change):
                    report = self.audit(require_clocks=True)
                    self.assertTrue(report["covered"])
                    self.assertTrue(report["clock_gaps"])

    def test_diagnostic_exit_requires_both_coverage_and_clocks(self):
        clocks = self.add_clocks()
        for available in (True, False):
            if not available:
                clocks["driver"][1]["ptp_ns"] = None
            self.audit()
            result = subprocess.run([sys.executable, "-B", "-m", witness.__name__, "--require-clocks",
                                     "--audit", self.results, self.revision], capture_output=True)
            self.assertEqual(result.returncode, 0 if available else 1, result.stderr)
            report = json.loads(result.stdout)
            self.assertTrue(report["covered"])
            self.assertEqual(report["clock_gaps"], [] if available else ["driver after missing ptp_ns"])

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
        opening = self.add_clocks()["driver"][0]
        for request in (b"0\n", b"before\n0\n0\n", b"before\n0\nafter\n", b"before\n0\n1\n"):
            with self.subTest(request=request), patch.object(witness.host_clock, "snapshot", return_value=opening), \
                 self.assertRaisesRegex(ValueError, "request"):
                witness.respond(BytesIO(request), BytesIO())
        with self.assertRaisesRegex(ValueError, "response"):
            witness.probe(BytesIO(b'{"seq":0,"stamp_ns":9}\n'), BytesIO(), None, 1)
