"""Check that the rehearsal runs the recorded pair, and that its replay notices changes, without a server."""
import gzip
from hashlib import sha256
import json
from types import SimpleNamespace
from unittest import TestCase

from evidence.server_build.b9923a21.rollout import run as rc10
from . import replay, run as test


class Pair(TestCase):
    def test_selected_apps(self):
        args = SimpleNamespace(groups=[], rss_rollup=False, output=None)
        old, new = test.Monitor(args, {}).targets
        test.edge.distinct(old.record, old.digest, new)
        self.assertEqual([old.record["revision"], new.record["revision"]], [rc10.RC10, test.RC11])
        self.assertEqual(old.digest, "71db0295015e02dccd075d1a52bce87db223f4c0baa8a36611cf9a055ee11db8")
        self.assertEqual(new.digest, "90610671d7a6725ff8dad18bafe33673db1eddc4dec5d4528f1e51a9478e111d")

    def test_earlier_pair_is_unchanged(self):
        args = SimpleNamespace(groups=[], rss_rollup=False, output=None)
        old, new = rc10.Monitor(args, {}).targets
        self.assertEqual([old.record["revision"], new.record["revision"]], [rc10.RC9, rc10.RC10])


class Replay(TestCase):
    def setUp(self):
        self.report = json.loads((replay.HERE / "report.json").read_bytes())
        self.traffic = gzip.decompress((replay.HERE / "traffic.json.gz").read_bytes())
        self.trace = (replay.HERE / "switches.trace").read_text()

    def test_notice_a_lost_reply(self):
        replay.check(self.report, self.traffic, self.trace, 0)
        data = json.loads(self.traffic)
        # Even with a matching digest, one missing nginx attempt must fail.
        data["log"] = data["log"].split("\n", 1)[1]
        raw = json.dumps(data, separators=(",", ":")).encode()
        self.report["traffic_sha256"] = sha256(raw).hexdigest()
        with self.assertRaises(ValueError):
            replay.check(self.report, raw, self.trace, 0)

    def test_notice_another_outcome(self):
        row = self.report["outcomes"][1]
        row["Completed"] -= 1
        row["TransportFailed"] = 1
        with self.assertRaisesRegex(ValueError, "exchange count"):
            replay.check(self.report, self.traffic, self.trace, 0)
