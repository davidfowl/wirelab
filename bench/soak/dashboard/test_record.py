"""No network or traffic. Replay saved samples and exercise the attempt ledger."""
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from . import record, report


def bundle(server="C#", count=20, legacy=False, **changes):
    with Path(record.__file__).parents[1].joinpath("results.csv").open() as stream:
        rows = [row for row in csv.DictReader(stream) if row["server"] == server][:count]
    if not legacy:
        for row in rows:
            row.update(active_ns=31_000_000_000, server_cpu_ns=32_000_000_000, client_cpu_ns=7_000_000_000,
                       before_settle_kib=80000, steady_count=20, steady_min=10, steady_max=20)
    rows[-1].update(changes)
    text = io.StringIO()
    writer = csv.DictWriter(text, record.BASE_FIELDS if legacy else record.FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("periods.csv", text.getvalue())
    data = buf.getvalue()
    artifact = dict(id=5, expired=False, digest="sha256:" + hashlib.sha256(data).hexdigest(),
                    size_in_bytes=len(data))
    return artifact, data


def job(outcome="success"):
    return dict(id=2, conclusion=outcome, steps=[dict(name=record.TRAFFIC, conclusion=outcome)])


def replay(**changes):
    artifact, data = bundle(**changes)
    return record.lane("csharp", job(), artifact, True, lambda _: data)


class Evidence(unittest.TestCase):
    def test_policy(self):
        self.assertEqual(record.profile("HEAD"), record.REVIEWED,
                         "review the new workflow, workload and limits before recording")
        self.assertEqual(record.PERIODS, 20)
        self.assertEqual(replay()["status"], "pass")
        self.assertEqual(replay(slowest_ms=2000)["status"], "pass")
        for key, value in dict(errors=1, free=0, slowest_ms=2000.01, sockets=999,
                               peak_kib=200000, quiet_kib=160000).items():
            with self.subTest(key=key):
                self.assertEqual(replay(**{key: value})["status"], "fail")

    def test_resources_and_progress(self):
        baseline = replay()
        self.assertEqual(baseline["metrics"]["active_ns"], 620_000_000_000)
        self.assertEqual(baseline["metrics"]["server_cpu_ns"], 640_000_000_000)
        self.assertEqual(baseline["metrics"]["client_cpu_ns"], 140_000_000_000)
        for change, fewest in ((dict(steady_count=19), None), (dict(steady_min=0), 0)):
            lane = replay(**change)
            self.assertEqual(lane["metrics"]["served"], baseline["metrics"]["served"])
            self.assertEqual(lane["metrics"]["steady_min"], fewest)
            self.assertEqual((lane["status"], lane["reasons"]), ("fail", ["steady client progress"]))
        ceiling = baseline["rows"][0]["ceiling_kib"]
        self.assertEqual(replay(before_settle_kib=ceiling)["status"], "pass")
        self.assertEqual(replay(before_settle_kib=ceiling + 1)["reasons"], ["peak RSS"])
        for change in (dict(steady_max=9), dict(served=1), dict(active_ns=0), dict(server_cpu_ns="")):
            self.assertEqual(replay(**change)["status"], "incomplete")

    def test_legacy_evidence_cannot_pass_as_current(self):
        self.assertEqual(replay(legacy=True)["status"], "incomplete")
        artifact, data = bundle(legacy=True)
        lane = record.lane("csharp", job(), artifact, False, lambda _: data)
        self.assertEqual(len(lane["rows"]), 20)
        self.assertEqual(lane["reasons"], ["profile needs review"])
        old = dict(metrics=dict(served=1000))
        lines = report.resource_table(dict(lanes=dict(csharp=old, blood=old)))
        self.assertIn("| C# | — | — | — | — |", lines)

    def test_threads(self):
        rows = replay()["rows"]
        for row in rows[8:10]:
            row["threads"] = 999
        self.assertEqual(record.measure("C#", rows)[1], [])
        rows[10]["threads"] = 999
        self.assertEqual(record.measure("C#", rows)[1], ["threads"])
        rows = replay()["rows"]
        rows[8]["threads"] += 1
        with patch.dict(record.PLAN_KIB, Blood=record.PLAN_KIB["C#"]):
            self.assertEqual(record.measure("Blood", rows)[1], ["threads"])

    def test_first_quiet_sample_can_be_the_peak(self):
        rows = replay()["rows"]
        first = rows[0]
        first["quiet_kib"] = first["ceiling_kib"]
        self.assertEqual(record.measure("C#", rows)[1], [])
        # The other nineteen samples and every VmHWM reading stay below
        # the allowance. Quiet growth is negative in both cases.
        first["quiet_kib"] += 1
        metrics, reasons = record.measure("C#", rows)
        self.assertEqual(reasons, ["peak RSS"])
        self.assertEqual(metrics["peak"], first["quiet_kib"] / 1024)

    def test_early_growth_can_exceed_half_run_growth(self):
        # Local Rattle echo run at 5104d581, fixed_length/longer/samples.csv.
        # Twelve rounds illustrate the comparison, never a hosted result.
        quiet = [3884, 4936, 5032, 5072, 5112, 5152, 5176, 5224, 5248, 5256, 5264, 5280]
        first, high, change, excess = report.early_growth(quiet)
        self.assertEqual((first, high, round(change, 1), excess), (3884, 5032, 29.6, True))
        self.assertEqual(round(100 * (max(quiet[6:]) / max(quiet[:6]) - 1), 1), 2.5)
        self.assertEqual(report.early_growth([3884] * 12), (3884, 3884, 0, False))

    def test_early_warning_keeps_the_job_verdict(self):
        lane = replay()
        rows = lane["rows"]
        for row in rows:
            row["quiet_kib"] = 80000
        for high, flag in ((88000, "No"), (88001, "**Yes**")):
            rows[1]["quiet_kib"] = rows[11]["quiet_kib"] = high
            lane["metrics"], reasons = record.measure("C#", rows)
            self.assertEqual(reasons, [])
            before = json.dumps(lane)
            self.assertEqual(report.quiet_cells(lane), f"80,000 | {high:,} | +10.00% | {flag} | +0.00%")
            self.assertEqual(json.dumps(lane), before)

    def test_missing_early_evidence(self):
        for lane in (replay(count=3), dict(replay(), status="incomplete")):
            self.assertIn("Unavailable", report.quiet_cells(lane))
        for changes in (dict(period=1), dict(quiet_kib=0), dict(quiet_kib=None)):
            lane = replay()
            lane["rows"][0].update(changes)
            self.assertIn("Unavailable", report.quiet_cells(lane))

    def test_missing_or_malformed(self):
        for changes in (dict(count=1), dict(server="Blood"), dict(period=0),
                        dict(slowest_ms="nan"), dict(free="-1"), dict(errors="text"),
                        dict(ceiling_kib=999999)):
            with self.subTest(changes=changes):
                lane = replay(**changes)
                self.assertEqual(lane["status"], "incomplete")
                self.assertIsNone(lane["metrics"])

    def test_terminal_failure_beats_good_samples(self):
        artifact, data = bundle()
        for outcome, expected in [("failure", "fail"), ("cancelled", "incomplete")]:
            lane = record.lane("csharp", job(outcome), artifact, True, lambda _: data)
            self.assertEqual(lane["status"], expected)
        self.assertEqual(record.lane("csharp", {}, artifact, True, lambda _: data)["status"], "incomplete")
        for a, compatible in [(None, True), (dict(artifact, expired=True), True),
                              (artifact, False), (dict(artifact, digest="sha256:" + "0"*64), True)]:
            lane = record.lane("csharp", job(), a, compatible, lambda _: data)
            self.assertEqual(lane["status"], "incomplete")
            self.assertIsNone(lane["metrics"])

    @patch.dict("os.environ", SOAK_RUN_ID="17")
    def test_retry_preserves_failure_and_gap(self):
        run = dict(id=17, run_attempt=2, path=".github/workflows/nightly-soak.yml",
                   head_repository={"full_name": record.REPO}, head_sha="a"*40,
                   event="schedule", head_branch="main", status="completed",
                   run_started_at="2026-12-26T03:35:00Z", conclusion="success")
        artifact, data = bundle()

        def api(path):
            if path.startswith("workflows/"):
                return json.dumps(dict(workflow_runs=[dict(run, head_branch="other", id=19),
                                                      dict(run, status="queued", id=18)]))
            if path == "runs/17":
                return json.dumps(run)
            if path.endswith("/jobs"):
                n = int(path.split("/")[-2])
                j = job("failure" if n == 1 else "success")
                return json.dumps(dict(jobs=[dict(j, name="Mixed traffic (C#)", run_attempt=n,
                                                  head_sha=run["head_sha"])]))
            if path.endswith("/attempts/1"):
                return json.dumps(dict(run_started_at="2026-12-26T03:21:00Z", conclusion="failure"))
            if "/artifacts?" in path:
                return json.dumps(dict(artifacts=[
                    dict(artifact, name=f'soak-csharp-{run["head_sha"]}-{n}') for n in (1, 2)]))
            self.assertEqual(path, "artifacts/5/zip")
            return data

        with tempfile.TemporaryDirectory() as temp, patch.object(record, "profile", return_value=record.REVIEWED):
            root = Path(temp)
            record.collect(root / "runs", api)
            header = report.build(root)
            self.assertIn("Quiet memory after traffic", header)
            self.assertIn("| C# | 83,972 | 84,876 | +1.08% | No | -0.07% |", header)
            before = {p.name: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            record.collect(root / "runs", api)
            report.build(root)
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.rglob("*") if p.is_file()})
            with (root / "history.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([r["status"] for r in rows], ["fail", "incomplete", "pass", "incomplete"])
            page = (root / "README.md").read_text()
            self.assertEqual(page.count("| C# | 83,972 | 84,876 |"), 2)
            self.assertEqual(page.count("| Blood | Unavailable |"), 2)
            for text in ("17-1", "17-2", "All seven criteria remain open", "missing or expired CSV"):
                self.assertIn(text, page)
            self.assertIn("| Periods | Checked replies | Errors |", page)
            self.assertEqual(rows[2]["server_cpu_ns"], "640000000000")
            self.assertEqual(rows[3]["steady_min"], "")
            self.assertIn("| C# | 620.00 s | 640.00 s | 140.00 s | 10 |", page)
            served = int(rows[2]["served"])
            self.assertIn(f"| **PASS** | 20/20 | {served:,} | 0 |", page)
            self.assertIn("missing or expired CSV | 0/20 | — | — |", page)
            self.assertIn(f"| Native Rattle | [Separate runs]({report.BASE}/tree/main/bench/soak/rattle)"
                          " | — | — | — | — | — | — | — |", page)
            self.check_readiness(page)

    def check_readiness(self, page):
        # The latest attempt contains both a pass and a missing lane.
        # Neither may erase historical misses or qualify a release.
        self.assertIn("No build qualifies for deployment.", page)
        for miss in ("151 of 460 shutdowns", "3 of 8 launches", "13 of 16 ordinary"):
            self.assertIn(miss, page)
        table = page.split("## Production readiness", 1)[1].split("### ", 1)[0]
        rows = [line.split("|")[1:-1] for line in table.splitlines() if line.startswith("| [")]
        self.assertEqual(len(rows), 7)
        for issue in (6, 7, 8, 4, 9, 10, 11):
            with self.subTest(issue=issue):
                matches = [row for row in rows if f"{report.BASE}/issues/{issue})" in row[0]]
                self.assertEqual(len(matches), 1)
                _, evidence, remaining = matches[0]
                self.assertIn(f"]({report.BASE}/", evidence)
                self.assertTrue(remaining.strip())

    def test_comparison(self):
        passed = dict(replay(), run=17, attempt=1)
        failed = replay(errors=1)
        self.assertEqual(report.movement([passed, failed]), "Regression")
        self.assertIn("17-1", report.movement([passed, failed, replay()]))
