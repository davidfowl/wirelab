"""Use paired test outputs and simulated traffic. No sockets or server programs."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from bench.soak.origin import test_continuous, test_resources
from . import soak, test_soak, trial
from .trial import fingerprint, proxied, scoring


class PlannedOrigin(TestCase):
    def archive(self, language):
        roots, kept, kit, files = test_soak.Soak.pair(self, language)
        base = kept.parent
        record = base / f"{language}.json"
        record.write_text(json.dumps(kit))
        manifest = dict(language=language, revision=kit["revision"], harness="b" * 40,
                        kit_sha256=fingerprint(record), route_args=soak.route_args(language),
                        passed=list(trial.ROOTS), files=files)
        (base / "load").mkdir()
        (base / "load" / record.name).write_text(json.dumps(manifest))
        nginx = base / "nginx"
        nginx.write_bytes(b"proxy")
        (base / "interop").mkdir()
        (base / "interop/SHA256SUMS").write_text(f"{fingerprint(nginx)}  peers/nginx/objs/nginx\n")
        archive = base / f"load-{language}.zip"
        with ZipFile(archive, "w") as source:
            source.writestr("soak.json", json.dumps(manifest))
            for prefix, tree in zip(trial.ROOTS.values(), roots, strict=True):
                for name in files:
                    source.write(tree / name, prefix + name)
        (base / "archives.csv").write_text(f"name,sha256\n{archive.name},{fingerprint(archive)}\n")
        return base, archive, nginx

    def select(self, base, archive, language, root):
        with patch.object(trial.subprocess, "check_output", return_value=proxied.TEMPLATE.read_bytes()):
            return trial.selected(base, archive, "a" * 40, language, root)

    def test_check_supporting_files_and_restore_command(self):
        for language, changed in (("dotnet", "Probe.runtimeconfig.json"),
                                  ("blood", "soak"), ("rattle", "soak.verdict")):
            base, archive, nginx = self.archive(language)
            name = trial.SERVERS[language]
            original = trial.run.SERVERS[name]
            for root in trial.ROOTS:
                expected = self.select(base, archive, language, root)
                with self.subTest(language=language, root=root), trial.staged(expected, base, archive, nginx) as verify:
                    self.assertEqual(verify()["candidate"]["root"], root)
                    with patch.object(proxied, "settings", return_value={"connections": 512}), self.assertRaises(ValueError):
                        verify()
                    program = Path(trial.run.SERVERS[name][-1])
                    program.with_name(changed).write_bytes(b"changed")
                    with self.assertRaises(ValueError):
                        verify()
                self.assertIs(trial.run.SERVERS[name], original)

    def test_wrong_archive_or_plan_before_launch(self):
        base, archive, nginx = self.archive("rattle")
        expected = self.select(base, archive, "rattle", "left")
        receipt = expected["candidate"]
        for change in (dict(root="longer-right"), dict(language="blood"), dict(revision="c" * 40),
                       dict(archive_sha256="a" * 64), dict(harness="c" * 40), dict(kit_sha256="a" * 64),
                       dict(route_args=["64", "33554432", "512"]), dict(files={}), dict(passed=["left"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                scoring.check_candidate(dict(expected, candidate=receipt | change), expected)
        with self.assertRaises(ValueError):
            scoring.check_candidate(expected, None)
        with trial.staged(expected, base, archive, nginx) as verify:
            nginx.write_bytes(b"wrong proxy")
            with self.assertRaises(ValueError):
                verify()
        with archive.open("ab") as stream:
            stream.write(b"another archive with the same programs")
        with self.assertRaises(ValueError):
            self.select(base, archive, "rattle", "left")

    def test_receipt_requires_post_drain_check(self):
        # Use the actual two-record writer and scorer on one simulated window.
        self.enterContext(patch.object(trial.demand, "PERIODS", 1))
        base, archive, nginx = self.archive("dotnet")
        expected = self.select(base, archive, "dotnet", "left")
        start = test_resources.START
        plan = base / "plan.json"
        plan.write_text(json.dumps(dict(expected, rate=200, uncertainty_ns=0,
                                        driver_start_ns=start, origin_start_ns=start)))
        group = base / "group"
        group.mkdir()
        identity = dict(pid=1, start_ticks=2, group_inode=group.stat().st_ino)
        opening = dict(origin=identity, ended_ns=start - 2, sha256="d" * 64)
        receipt = dict(sample=opening, accepted_ns=start - 1)
        placement = dict(origin_group=group, samples=base / "samples")
        offers = dict(test_continuous.uninterrupted(), start_ns=start, ready_ns=start)
        summary = test_continuous.summary(offers)
        log = base / "attempts.log"
        log.write_text(summary["attempt_log"])
        cpu = dict(start_ns=start, uncertainty_ns=0, origin_identity=identity, opening=opening, peak_bytes=1,
                   hwm_kib=1, rss_limit_kib=10, windows=[dict(window=1)], misses=[], uncertain_windows=[])

        async def send(traffic, seconds, *, start_ns):
            traffic.completed = [row["checked"] for row in offers["lanes"]]
            traffic.served = sum(traffic.completed)
            traffic.record(offers)

        async def recover(traffic, seconds, pid, origin, row):
            row.update(summary["recovery"])

        with (trial.staged(expected, base, archive, nginx) as verify,
              patch.object(trial.resources, "observing", return_value=nullcontext(receipt)) as observer,
              patch.object(proxied.time, "monotonic_ns", return_value=start - 1) as clock,
              patch.object(proxied.admission, "origin_server", return_value=nullcontext((8000, 1))),
              patch.object(proxied, "origin_identity", return_value=identity),
              patch.object(proxied.trial, "edge", return_value=nullcontext((9000, None, log))),
              patch.object(proxied.Traffic, "run", send),
              patch.object(proxied.recovery, "baseline", AsyncMock(return_value=summary["recovery"]["baseline"])),
              patch.object(proxied.recovery, "observe", recover),
              patch.object(proxied.run, "ask", AsyncMock(return_value=b"33554432")),
              patch.object(trial.resources, "replay", return_value=cpu), redirect_stdout(StringIO())):
            path = base / "traffic"
            self.assertEqual(proxied.measure("C#", nginx, 200, 30, path, start_ns=start,
                                             plan_path=plan, verify_candidate=verify, **placement), 0)
            result = scoring.score(plan, path, None, candidate_inputs=expected)
            self.assertEqual(result["candidate"], expected["candidate"])
            self.assertEqual(scoring.status(result), 0)
            with patch.dict(cpu, opening=dict(opening, sha256="e" * 64)), self.assertRaises(ValueError):
                scoring.score(plan, path, None, candidate_inputs=expected)
            for change in (dict(root="longer-right"), dict(harness="c" * 40)):
                alternate = dict(expected, candidate=expected["candidate"] | change)
                with self.assertRaises(ValueError):
                    scoring.score(plan, path, None, candidate_inputs=alternate)
            with self.assertRaises(ValueError):
                scoring.score(plan, path, None)
            partial = base / "partial"
            checks = iter([verify(), dict(expected, app={})])
            with self.assertRaises(ValueError):
                proxied.measure("C#", nginx, 200, 30, partial, start_ns=start, plan_path=plan,
                                verify_candidate=lambda: next(checks), **placement)
            last = json.loads(partial.read_text().splitlines()[-1])
            self.assertTrue(last["drained"])
            self.assertNotIn("candidate", last)
            with self.assertRaises(ValueError):
                scoring.score(plan, partial, None, candidate_inputs=expected)
            with patch.object(proxied.Traffic, "run", new_callable=AsyncMock) as dispatch:
                with self.assertRaisesRegex(ValueError, "left the selected"):
                    proxied.measure("C#", nginx, 200, 30, base / "moved", start_ns=start, plan_path=plan,
                                    verify_candidate=verify, origin_group=base, samples=placement["samples"])
                clock.return_value = start
                for cause, exception in (("late", ValueError), ("shared", trial.resources.WrongHost)):
                    if cause == "shared":
                        observer.side_effect = trial.resources.WrongHost("shared")
                    rejected = base / cause
                    with self.assertRaises(exception):
                        proxied.measure("C#", nginx, 200, 30, rejected, start_ns=start, plan_path=plan,
                                        verify_candidate=verify, **placement)
                    result = json.loads(rejected.read_text())
                    self.assertFalse(result["drained"])
                    self.assertNotIn("candidate", result)
                dispatch.assert_not_called()
