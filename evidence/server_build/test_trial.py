"""Offline unit tests. Run as a module for one private loopback listener check."""
import argparse
import asyncio
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from bench.soak.origin import CONNECTIONS, WORKERS, admission, recovery, resources, test_continuous, test_resources
from . import soak, test_soak, trial
from .trial import fingerprint, proxied, scoring


class PlannedOrigin(TestCase):
    def archive(self, language, *, probe_revision=None):
        roots, kept, kit, files = test_soak.Soak.pair(self, language, probe_revision=probe_revision)
        base = kept.parent
        record = base / f"{language}.json"
        record.write_text(json.dumps(kit))
        manifest = dict(language=language, revision=kit["revision"], harness="b" * 40,
                        kit_sha256=fingerprint(record), route_args=soak.route_args(language),
                        passed=list(trial.ROOTS), files=files)
        if probe_revision:
            manifest.update(probe_revision=probe_revision, outcome_args=[*manifest["route_args"], "--outcomes"])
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

    def test_inspection_and_replay_select_the_same_measured_writer(self):
        probe = "c" * 40
        base, archive, nginx = self.archive("dotnet", probe_revision=probe)
        resources = base / "resources"
        (resources / "writer").mkdir(parents=True)
        (base / "load/dotnet.json").rename(resources / "writer/measured.json")
        (resources / "archives.csv").write_text(
            f"name,sha256\nwriter-half-load.zip,{fingerprint(archive)}\n")
        common = ["trial", "--records", str(base), "--archive", str(archive), "--revision", "a" * 40,
                  "--root", "longer-right", "--probe-revision", probe, "--language"]
        inspect = ["--nginx", str(nginx)]
        replay = ["--plan", "plan", "--replay", "traffic", "samples"]
        with patch.object(trial.subprocess, "check_output", return_value=proxied.TEMPLATE.read_bytes()):
            with patch("sys.argv", [*common, "dotnet", *inspect]), redirect_stdout(StringIO()) as output:
                self.assertEqual(trial.main(), 0)
            expected = json.loads(output.getvalue())
            self.assertEqual(expected["candidate"]["probe_revision"], probe)
            self.assertEqual(expected["candidate"]["root"], "longer-right")
            with (patch("sys.argv", [*common, "dotnet", *replay]), redirect_stdout(StringIO()),
                  patch.object(scoring, "score", return_value={}) as score,
                  patch.object(scoring, "status", return_value=1)):
                self.assertEqual(trial.main(), 1)
                score.assert_called_once_with(Path("plan"), Path("traffic"), Path("samples"),
                                              candidate_inputs=expected)
            for language in ("rattle", "blood"):
                with self.subTest(language=language), self.assertRaisesRegex(ValueError, "only applies to C#"):
                    trial.selected(base, archive, "a" * 40, language, "left", probe_revision=probe)

    def test_separate_probe_must_match_the_reviewed_record(self):
        probe = "c" * 40
        base, archive, nginx = self.archive("dotnet", probe_revision=probe)
        expected = self.select(base, archive, "dotnet", "left")
        manifest = base / "load/dotnet.json"
        original = json.loads(manifest.read_bytes())
        args = archive, fingerprint(archive), base / "dotnet.json", "dotnet", "a" * 40, "b" * 40
        self.assertEqual(soak.verify(*args, probe_revision=probe), original)
        with self.assertRaises(ValueError):
            soak.verify(*args)
        with trial.staged(expected, base, archive, nginx) as verify:
            self.assertEqual(verify()["candidate"]["probe_revision"], probe)
            program = Path(trial.run.SERVERS["C#"][-1])
            program.write_text("Probe" + "a" * 40)
            with self.assertRaises(ValueError):
                verify()
        for other in ("d" * 40, None):
            changed = dict(original, probe_revision=other)
            if not other:
                del changed["probe_revision"]
            manifest.write_text(json.dumps(changed))
            with self.subTest(other=other), self.assertRaises(ValueError):
                self.select(base, archive, "dotnet", "left")
            candidate = dict(changed, root="left", archive_sha256=fingerprint(archive))
            with self.assertRaises(ValueError):
                scoring.check_candidate(dict(expected, candidate=candidate), expected)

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
        opening = dict(origin=identity, ended_ns=start - 2, sha256="d" * 64, listener=test_resources.LISTENER)
        receipt = dict(sample=opening, accepted_ns=start - 1)
        placement = dict(origin_group=group, samples=base / "samples")
        offers = dict(test_continuous.uninterrupted(), start_ns=start, ready_ns=start)
        summary = test_continuous.summary(offers)
        for key in ("baseline", "first", "last"):
            summary["recovery"][key] = dict(summary["recovery"][key], listener=test_resources.LISTENER)
        log = base / "attempts.log"
        log.write_text(summary["attempt_log"])
        cpu = dict(start_ns=start, uncertainty_ns=0, origin_identity=identity, opening=opening, peak_bytes=1,
                   listener=test_resources.LISTENER,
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
                with (patch.dict(opening, listener=dict(test_resources.LISTENER, inode=72)),
                      self.assertRaisesRegex(ValueError, "different listeners")):
                    proxied.measure("C#", nginx, 200, 30, base / "different", start_ns=start, plan_path=plan,
                                    verify_candidate=verify, **placement)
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


async def echo(port):
    peer = proxied.Peer(port)
    peer.ordinal = 0
    try:
        async with asyncio.timeout(proxied.paced.EXCHANGE_TIMEOUT):
            await peer.get(b"/echo?listener", b"?listener")
    finally:
        peer.close()


def listener_control(expected, records, archive, nginx):
    """Check attribution on a shared host without scoring resource usage."""
    name = expected["server"]
    result = dict(server=name)
    with trial.staged(expected, records, archive, nginx) as verify:
        verify()
        with admission.origin_server(name, WORKERS, proxied.run.BUDGET, connections=CONNECTIONS) as (origin, pid):
            initial = asyncio.run(recovery.baseline(pid, origin))
            before = resources.reading(pid, origin, None)
            with proxied.recorded_edge(nginx, origin, result) as (port, _, log):
                asyncio.run(echo(port))
                asyncio.run(proxied.capacity.logged(log, 1))
                after = resources.reading(pid, origin, before)
                final = asyncio.run(recovery.baseline(pid, origin))
            if (before["identity"] != after["identity"] or
                    not initial["listener"] == before["listener"] == after["listener"] == final["listener"]):
                raise ValueError("upstream owner changed")
            if result["attempt_log"] != f"0 GET /echo PASSED 127.0.0.1:{initial['listener']['port']} 200 200\n":
                raise ValueError("expected one request on the observed listener")
            result.update(listener=initial["listener"], placement_issues=[before["issues"], after["issues"]])
        verify()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path)
    parser.add_argument("revision")
    parser.add_argument("language", choices=trial.SERVERS)
    parser.add_argument("archive", type=Path)
    parser.add_argument("nginx", type=Path)
    args = parser.parse_args()
    expected = trial.selected(args.records, args.archive, args.revision, args.language, "left")
    print(json.dumps(listener_control(expected, args.records, args.archive, args.nginx)))
