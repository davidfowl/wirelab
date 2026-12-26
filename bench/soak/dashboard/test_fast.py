"""Replay selection, retries and missing jobs without starting any builds."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import fast, record, report

SHA = "a" * 40
START = "2026-12-26T08:52:47Z"
END = "2026-12-26T08:54:13Z"


def job(attempt, **checks):
    return dict(name="quick", id=123, status="completed", run_attempt=attempt, head_sha=SHA,
                started_at=START, completed_at=END, steps=[
                    dict(name=fast.STEPS[k][1], conclusion=status, started_at=START, completed_at=END)
                    for k, status in checks.items()])


class Fast(unittest.TestCase):
    def test_step_names_match_workflow(self):
        text = (Path(__file__).resolve().parents[3] / ".github/workflows" / fast.WORKFLOW).read_text()
        workflow = text.splitlines()[0].removeprefix("name: ")
        recorder = Path(__file__).resolve().parents[3] / ".github/workflows/soak-dashboard.yml"
        self.assertIn(f"'{workflow}'", recorder.read_text())
        for _, name in fast.STEPS.values():
            self.assertEqual(text.count("- name: " + name + "\n"), 1)

    def test_missing_is_not_a_pass(self):
        good = job(1, lean="success")
        result = fast.extract([good], SHA, 1)
        self.assertEqual(result["seconds"], 86)
        self.assertEqual(result["checks"]["lean"], dict(status="success", seconds=86))
        self.assertEqual(result["checks"]["blood"]["status"], "missing")
        for jobs in ([], [good, good], [dict(good, head_sha="b"*40)], [dict(good, run_attempt=2)],
                     [dict(good, steps=good["steps"] * 2)], [dict(good, steps=None)]):
            self.assertEqual(fast.extract(jobs, SHA, 1)["checks"]["lean"]["status"], "missing")
        self.assertIn("No completed", " ".join(report.fast_panel([])))

    @patch.dict("os.environ", FAST_RUN_ID="13")
    def test_failed_then_skipped(self):
        run = dict(id=13, run_attempt=2, path=".github/workflows/fast-checks.yml",
                   head_repository={"full_name": record.REPO}, head_branch="main", head_sha=SHA,
                   status="completed", event="push", run_started_at=END, conclusion="success")

        def api(path):
            if path.startswith("workflows/"):
                return json.dumps(dict(workflow_runs=[dict(run, id=12, path=".github/workflows/nightly-soak.yml"),
                                                      dict(run, id=14, head_branch="topic")]))
            if path == "runs/13":
                return json.dumps(run)
            if path == "runs/13/attempts/1":
                return json.dumps(dict(run_started_at=START, conclusion="failure"))
            if path == "runs/13/attempts/1/jobs":
                return json.dumps(dict(jobs=[job(1, lean="failure", tlc="cancelled")]))
            self.assertEqual(path, "runs/13/attempts/2/jobs")
            return json.dumps(dict(jobs=[job(2, lean="skipped", blood="success")]))

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fast.collect(folder / "checks", api)
            items = fast.history(folder)
            self.assertEqual([i["attempt"] for i in items], [1, 2])
            self.assertEqual(items[0]["checks"]["tlc"]["status"], "cancelled")
            lines = report.fast_panel(items)
            lean = next(line for line in lines if line.startswith("| Lean"))
            self.assertIn("SKIPPED", lean)
            self.assertIn("[FAILURE]", lean)
            self.assertIn("/attempts/1", lean)
            self.assertNotIn("SUCCESS", lean)
            with (folder / "checks.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 10)
            self.assertEqual([i["step_seconds"] for i in rows if i["status"] == "skipped"], [""])
            fast.collect(folder / "checks", api)
            self.assertEqual(fast.history(folder), items)
