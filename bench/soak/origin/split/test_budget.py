"""Synthetic clock limits only. No measured Dsv7 precision is assumed."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.azure import recovery
from . import budget, calibration
from .test_witness import fixture


def review(a=1, b=1):
    def limits(rate, digest):
        return dict(rate_ppb=rate, evidence_sha256=digest * 64, reference_ps=100,
                    resolution_ps=200, bracket_ps=200, other_ps=0)

    return dict(harness="e" * 40, rate=100, archive_sha256="f" * 64, vm_size="Standard_D4s_v7",
                reference="synthetic", origin=limits(a, "a"), driver=limits(b, "b"))


class Bounds(TestCase):
    def test_slow_driver_and_single_rounding(self):
        record = review()
        self.assertEqual(budget.derive(record), dict(drift_ppb=3, error_ns=1, minimum_opening_cost_ns=1810))
        record["driver"]["other_ps"] = 1
        self.assertEqual(budget.derive(record)["error_ns"], 2)
        self.assertEqual(budget.derive(review(20_000, 50_000))["drift_ppb"], 70_004)
        self.assertEqual(budget.derive(review(50_000, 20_000))["drift_ppb"], 70_002)

    def test_against_lean(self):
        # Check the implementation against the actual function in the theorem,
        # including exact multiples, fractional rates and asymmetric pairs.
        proof = Path(__file__).with_name("Rate.lean").read_text()
        cases = []
        for a in (0, 1, 2, 99, 1_000, 20_000, 1_000_000):
            for b in (0, 1, 2, 100, 50_000, 500_000, 1_000_000):
                if a or b:
                    q = budget.derive(review(a, b))["drift_ppb"]
                    cases.append(f"example : SplitClock.drift {a} {b} = {q} := by decide")
        subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], check=True,
                       input=proof + "\n" + "\n".join(cases), text=True)

    def test_opening_boundary_matches_the_real_scheduler(self):
        # At 4.8 million ppb, 603 seconds costs 2.8944 s in drift alone.
        # The sampler needs strictly more than 50 ms of the 3 s setup lead.
        record = review(4_800_000, 0)
        record["origin"]["other_ps"] = 55_599_998_000
        bounds = budget.derive(record)
        self.assertEqual(bounds["minimum_opening_cost_ns"], 2_949_999_999)
        exchange = dict(send_ns=1, stamp_ns=1, receive_ns=1, drift_ppb=4_800_000,
                        error_ns=bounds["error_ns"])
        with patch.object(calibration, "monotonic_ns", return_value=1):
            calibration.schedule(exchange, budget.SETUP_NS)
            exchange["error_ns"] += 1
            record["origin"]["other_ps"] += 1000
            with self.assertRaisesRegex(ValueError, "too little lead"):
                calibration.schedule(exchange, budget.SETUP_NS)
            with self.assertRaisesRegex(ValueError, "too little lead"):
                budget.derive(record)

    def test_impossible_and_incomplete_inputs(self):
        for record in (review(0, 0), review(False, 2), review(-1, 2), review(1, 10**9),
                       review(25_000_000, 0), review(1, 500_000_000),
                       review() | dict(rate=400), review() | dict(vm_size="Standard_D4s_v5"),
                       review() | dict(harness="main"), review() | dict(reference=" ")):
            with self.subTest(record=record), self.assertRaises(ValueError):
                budget.derive(record)
        for change in (dict(reference_ps=1.5), dict(other_ps=-1), dict(evidence_sha256=""),
                       dict(resolution_ps=10**12), dict(bracket_ns=3)):
            record = review()
            record["origin"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                budget.derive(record)
        record = review()
        del record["driver"]["bracket_ps"]
        with self.assertRaises(ValueError):
            budget.derive(record)


class Comparison(TestCase):
    def setUp(self):
        self.results = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.results / "clocks.json"
        record = review()
        record["driver"]["bracket_ps"] += 1
        self.path.write_text(json.dumps(record))
        self.digest = budget.audit(self.path)["review_sha256"]
        self.assertEqual(self.digest, sha256(self.path.read_bytes()).hexdigest())
        harness = record["harness"]
        (self.results / "transport.json").write_text(json.dumps(dict(harness=harness)))
        (self.results / "receipt").write_text(f"load {harness} {harness} 1\n")
        self.plan, _ = fixture()
        self.plan["clock_exchange"].update(drift_ppb=3, error_ns=2)
        self.plan.update(server="C#", rate=100, split_driver=True, collect_outcomes=True,
                         candidate=dict(archive_sha256=record["archive_sha256"], revision=recovery.RC10),
                         nginx="a" * 64, template="b" * 64, counter_sha256="e" * 64,
                         app={"Probe.dll": "c" * 64, "Http11.dll": "d" * 64})
        self.saved = self.results / "trial/plan.json"
        self.saved.parent.mkdir()

    def check(self, **change):
        self.saved.write_text(json.dumps(self.plan | change))
        return budget.audit(self.path, self.results, self.digest)

    def test_original_plan_and_failure_retained(self):
        result = self.check()
        self.assertEqual(result["plan_sha256"], sha256(self.saved.read_bytes()).hexdigest())
        self.assertEqual(result["guest_exit"], 1)
        self.assertEqual(result["scope"], "arithmetic only")

    def test_does_not_accept_a_new_budget_or_understatement(self):
        for key in ("drift_ppb", "error_ns"):
            exchange = self.plan["clock_exchange"]
            for delta in (-1, 1):
                with self.subTest(key=key, delta=delta), self.assertRaisesRegex(ValueError, key):
                    self.check(clock_exchange=exchange | {key: exchange[key] + delta})
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.check()

    def test_mismatched_workload_or_run(self):
        for change in (dict(rate=200), dict(rate=400, stress=True), dict(local_resources=True),
                       dict(control_archive="f" * 64), dict(candidate=dict(archive_sha256="b" * 64))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(**change)
        (self.results / "transport.json").write_text(json.dumps(dict(harness="d" * 40)))
        with self.assertRaisesRegex(ValueError, "harness"):
            self.check()
        with self.assertRaisesRegex(ValueError, "both"):
            budget.audit(self.path, self.results)

    def test_explicit_candidate_is_independent_of_main(self):
        revision = "d51511ae8699eb29d245fb567d4023be4c765568"
        with self.assertRaisesRegex(ValueError, "explicit candidate revision"):
            self.check(candidate=self.plan["candidate"] | dict(revision=revision))
        target, _, _ = recovery.select(revision)
        record = json.loads(self.path.read_bytes()) | dict(revision=revision, archive_sha256=target.digest)
        harness = record["harness"]
        self.path.write_text(json.dumps(record))
        before = budget.audit(self.path)
        self.assertEqual(before["revision"], revision)
        self.digest = before["review_sha256"]
        self.plan["candidate"] = dict(target.record, archive_sha256=target.digest, root="left")
        hosts = self.results / "load-hosts.json"
        sizes = dict(origin=record["vm_size"], driver=record["vm_size"], harness=harness)
        hosts.write_text(json.dumps(sizes))
        receipt = self.results / "receipt"
        for left, right in ((revision, harness), (harness, harness), (revision, revision)):
            receipt.write_text(f"load {left} {right} 0\n")
            with self.subTest(left=left, right=right), self.assertRaises(ValueError):
                self.check()
        receipt.write_text(f"load {harness} {revision} 2\n")
        self.assertEqual(self.check()["guest_exit"], 2)
        for change in (dict(revision=harness), dict(root="other"), dict(files={}), dict(archive_sha256="0" * 64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(candidate=self.plan["candidate"] | change)
        for key in sizes:
            hosts.write_text(json.dumps(sizes | {key: "other"}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
        for change in (dict(revision=harness), dict(revision="d51511ae"), dict(archive_sha256="0" * 64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                budget.derive(record | change)
