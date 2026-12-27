"""Check isolation and keep candidate measurements bound to the right adapter."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import capture, replay, source


class Scope(TestCase):
    def test_only_worker_changes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = source.prepare(root)
            source.apply(root, "activation/hold")
            source.check(root, original, True)
            with self.assertRaisesRegex(ValueError, "source scope"):
                source.check(root, original, False)
            # Even a harmless edit outside the stated scope invalidates the comparison.
            with (root / "src/rattle/src/request_body.rs").open("ab") as stream:
                stream.write(b"\n")
            with self.assertRaisesRegex(ValueError, "source scope"):
                source.check(root, original, True)

    def test_native_verdict(self):
        with TemporaryDirectory() as tmp:
            app = Path(tmp) / "ordinary"
            app.write_bytes(b"same")
            app.chmod(0o700)
            digest = capture.sha256(app.read_bytes()).hexdigest()
            app.with_suffix(".verdict").write_bytes(b"different")
            with self.assertRaisesRegex(ValueError, "verdict"):
                capture.identify(app.parent, {app.name: digest})
            app.with_suffix(".verdict").write_bytes(app.read_bytes())
            capture.identify(app.parent, {app.name: digest})
            with self.assertRaisesRegex(ValueError, "wrong ordinary"):
                capture.identify(app.parent, {app.name: "0"*64})


class Samples(TestCase):
    def check(self, plan, alter):
        hashes = capture.pins()
        path = capture.HERE / "first" / plan
        order, _ = replay.block(path, plan, False, hashes)
        alter(order)
        with patch.object(replay.prior, "load", return_value=order), self.assertRaises(ValueError):
            replay.block(path, plan, False, hashes)

    def test_swapped_build(self):
        for plan in ("cold", "equal"):
            self.check(plan, lambda data: data[0][0].update(sha256=capture.pins()["ordinary"]))

    def test_lost_progress(self):
        for key in ("steady_min", "server_cpu_ns", "driver_ns", "free"):
            with self.subTest(key=key):
                self.check("equal", lambda data: data[1][-1].update({key: 0}))

    def test_client_clock(self):
        def outside(data):
            row = data[1][-1]
            row["queued_ns"] = row["active_ns"]
        self.check("cold", outside)

    def test_separate_limits(self):
        def change_peak(data):
            row = data[0][-1]
            row["over_peak"] = 1 - row["over_peak"]

        def hide_late_get(data):
            data[1][-1]["slowest_ms"] = 2001
            data[0][-1]["misses"] = 0

        for plan in ("cold", "equal"):
            self.check(plan, change_peak)
            self.check(plan, hide_late_get)


class Mapping(TestCase):
    def test_rejected_staged_expectation(self):
        row, = replay.prior.records(capture.HERE / "controls/waits.jsonl")
        digest = capture.pins()["ordinary"]
        staged = replay.controls.control.check
        with self.assertRaisesRegex(ValueError, "expected one full unmap"):
            staged(row, "handoff", digest)
        replay.controls.ordinary_waits(row, digest)
        # Same expirations, different release. The staged predicate
        # accepts its own size. Neither accepts a missing unmap.
        event, = [e for log in row["waits"][1] for e in log if e[0] == "munmap"]
        event[1] = 4608 * 1024
        staged(row, "handoff", digest)
        with self.assertRaisesRegex(ValueError, "ordinary full unmap"):
            replay.controls.ordinary_waits(row, digest)
        event[0] = "madvise"
        with self.assertRaisesRegex(ValueError, "ordinary full unmap"):
            replay.controls.ordinary_waits(row, digest)
        with self.assertRaisesRegex(ValueError, "expected one full unmap"):
            staged(row, "handoff", digest)


class Shipping(TestCase):
    def test_current_misses_survive_replay(self):
        from . import shipping
        for reverse, series in ((False, "first"), (True, "review")):
            path = capture.HERE / "shipping" / series
            order = replay.prior.load(path / "inherit")
            flags = replay.prior.records(path / "inherit.jsonl")
            with (patch.object(shipping.checks, "ARMS", shipping.BUILDS),
                  patch.object(shipping.checks, "PINS", shipping.manifest())):
                def check():
                    return shipping.checks.block(order, flags, reverse)

                for row in check():
                    self.assertEqual((row["served"], row["misses"], row["over"]), (6144, 2, 1))
                    a, b, c = row["quiet_series"]
                    self.assertGreater(10 * min(b, c), 11 * a)
                current, = [a for a in order[0] if a["build"] == "current"]
                current["misses"] -= 1
                with self.assertRaisesRegex(ValueError, "missing driver miss"):
                    check()
                current["misses"] += 1
                current["sha256"] = capture.pins()["ordinary"]
                with self.assertRaisesRegex(ValueError, "wrong builds"):
                    check()
