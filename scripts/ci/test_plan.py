import unittest
from unittest.mock import patch

from .plan import ALL, MODELS, SERVERS, plan, select


class Selection(unittest.TestCase):
    def test_no_unrelated_builds(self):
        self.assertEqual(select(["docs/guide.md", "src/csharp/README.md", "bench/soak/run.py"]), set())
        self.assertEqual(select(["src/csharp/Target.cs"]), {"csharp"})
        self.assertEqual(select(["workspace.blood"]), {"blood", "vigil"})
        self.assertEqual(select(["vigil/models/shutdown.vigil"]), {"vigil"})
        self.assertEqual(select(["spec/vigil/idle_retry.vigil"]), {"vigil"})
        self.assertEqual(select(["spec/vigil/traces/reuse.trace"]), {"vigil"})
        self.assertEqual(select(["spec/vigil/README.md"]), set())
        self.assertEqual(select(["vigil/src/model.blood", "vigil/README.md"]), {"vigil"})
        self.assertEqual(select(["vigil/README.md"]), set())
        self.assertEqual(select(["examples/blood/main.blood"]), {"blood"})
        self.assertEqual(select(["src/rattle/examples/hello.rs"]), {"rattle"})
        self.assertEqual(select(["conformance/cases.json"]), SERVERS)
        self.assertEqual(select(["scripts/ci/server.sh"]), ALL)

    def test_contract_dependencies(self):
        self.assertEqual(select(["lean/StreamLength.lean"]), {"lean"})
        self.assertEqual(select(["tla/Admission.cfg"]), {"tlc"})
        self.assertEqual(select(["conformance/check.py"]), MODELS)
        for name, path in [("csharp", "RequestBodyBudget.cs"), ("blood", "application.blood"),
                           ("rattle", "src/lib.rs")]:
            self.assertEqual(select([f"src/{name}/{path}"]), {name} | MODELS)

    def test_catch_up(self):
        self.assertEqual(plan(""), ALL)
        with patch("subprocess.run") as check, patch("subprocess.check_output") as diff:
            check.return_value.returncode = 1
            self.assertEqual(plan("previous"), ALL)
            check.return_value.returncode = 0
            diff.return_value = b"src/blood/request.blood\0src/csharp/Target.cs\0"
            self.assertEqual(plan("previous"), {"blood", "csharp"})
            diff.assert_called_once_with(["git", "diff", "--no-renames", "--name-only", "-z", "previous", "HEAD"])
