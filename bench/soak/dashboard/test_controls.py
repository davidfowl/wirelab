"""Replay a failed and a retried run of the controls without starting any."""
import json
from pathlib import Path
import re
import tempfile
import unittest

from . import controls, record, report

SHA = "a" * 40
START = "2026-12-28T01:41:07Z"
LATER = "2026-12-28T02:31:07Z"
WORKFLOWS = Path(__file__).resolve().parents[3] / ".github/workflows"


def job(name, attempt=1, status="success"):
    return dict(name=name, id=7, status="completed", conclusion=status, run_attempt=attempt, head_sha=SHA,
                started_at=START, completed_at=LATER)


class Controls(unittest.TestCase):
    def test_names_match_the_workflow(self):
        text = (WORKFLOWS / controls.WORKFLOW).read_text()
        self.assertIn(f"'{text.splitlines()[0].removeprefix('name: ')}'", (WORKFLOWS / "soak-dashboard.yml").read_text())
        self.assertIn("name: ${{ matrix.kind }} ${{ matrix.part }} of ${{ matrix.of }}\n", text)
        numbers = re.search(r"kind: \['(.*)'\]\n *part: \[(.*)\]\n *of: \[(\d)\]", text)
        names = [f"{numbers[1]} {n} of {numbers[3]}" for n in numbers[2].split(", ")]
        names += [f"{kind} {part} of {of}" for kind, part, of in re.findall(r"- \{kind: (.*?), part: (\d), of: (\d),", text)]
        self.assertEqual(tuple(names), controls.PARTS)

    def test_missing_is_not_a_pass(self):
        good = [job(name) for name in controls.PARTS]
        self.assertEqual({p["status"] for p in controls.extract(good, SHA, 1).values()}, {"success"})
        first = controls.PARTS[0]
        for jobs in ([], good[1:], good + good[:1], [dict(good[0], head_sha="b" * 40)], [job(first, 2)]):
            self.assertEqual(controls.extract(jobs, SHA, 1)[first]["status"], "missing")
        self.assertIn("No completed", " ".join(report.controls_panel([])))

    def test_a_failure_shows_the_last_pass(self):
        run = dict(id=13, run_attempt=1, path=".github/workflows/controls.yml", head_repository={"full_name": record.REPO},
                   head_branch="main", head_sha=SHA, status="completed", event="schedule", run_started_at=LATER, conclusion="failure")

        def api(path):
            if path.startswith("workflows/"):
                return json.dumps(dict(workflow_runs=[run, dict(run, id=12, run_started_at=START, conclusion="success"),
                                                      dict(run, id=14, head_branch="topic")]))
            failed = path.startswith("runs/13/")
            return json.dumps(dict(jobs=[job(n, status="failure" if failed and n == controls.PARTS[1] else "success")
                                         for n in controls.PARTS]))

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            controls.collect(folder / "controls", api)
            items = controls.history(folder)
            self.assertEqual([i["run"] for i in items], [12, 13])
            text = "\n".join(report.controls_panel(items))
            self.assertIn("workflow **failure** · last pass", text)
            self.assertIn("runs/12/attempts/1", text)
            self.assertEqual((text.count("**FAILURE**"), text.count("**SUCCESS** | 50 min")), (1, len(controls.PARTS) - 1))


if __name__ == "__main__":
    unittest.main()
