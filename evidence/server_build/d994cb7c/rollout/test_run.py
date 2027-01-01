"""Check that the rehearsal runs the recorded pair, without starting a server."""
from types import SimpleNamespace
from unittest import TestCase

from evidence.server_build.b9923a21.rollout import run as rc10
from . import run as test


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
