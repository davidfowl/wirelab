"""Use the measured RC8 control to check cross-process evidence joins."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from . import application

CONTROL = Path(__file__).resolve().parents[4] / "evidence/server_build/97696b55/resources/observed"


class Application(TestCase):
    def setUp(self):
        self.plan = json.loads((CONTROL / "plan.json").read_text())
        batch, self.summary = map(json.loads, (CONTROL / "traffic.jsonl").read_text().splitlines())
        self.offers = batch["offers"]
        self.record = self.summary["application"]

    def test_failed_control_keeps_the_independent_measurements(self):
        report = application.review(CONTROL)
        self.assertTrue(report["control"])
        self.assertTrue(report["steady_offer_issues"])
        self.assertEqual(report["allocation"]["allocated_bytes"], 98_883_272)
        self.assertEqual(report["allocation"]["payload_bytes"], 72_540_383)
        self.assertEqual(report["queues"]["peaks"]["queued"], 58)
        self.assertEqual(report["misses"], ["unconfirmed listen limit", "accept queue"])

    def test_counter_identity_and_coverage(self):
        before, after = self.record["before"], self.record["after"]
        first, last = self.record["samples"][0], self.record["samples"][-1]
        for item, changes in (
            (self.record, dict(identity=dict(self.record["identity"], start_ticks=1))),
            (self.record, dict(counter_sha256="1" * 64)),
            (before, dict(ended_ns=first["began_ns"] + 1)),
            (after, dict(began_ns=last["ended_ns"] - 1)),
            (after, dict(pid=1)),
            (first, dict(sockets=3)),
            (last, dict(began_ns=self.summary["opening"]["origin_tail_ns"])),
        ):
            with self.subTest(changes=changes), patch.dict(item, changes), self.assertRaises(ValueError):
                application.score(self.plan, self.offers, self.summary)

    def test_capture_requires_descriptor_limit_before_launch(self):
        with patch.object(application.resource, "getrlimit", return_value=(512, 1024)), self.assertRaises(ValueError):
            application.preflight(None)
