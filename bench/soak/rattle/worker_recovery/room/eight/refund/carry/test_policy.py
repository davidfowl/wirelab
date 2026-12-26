"""Reuse the old totals to challenge which worker may call release_kept."""
import unittest
from unittest.mock import patch

from ..overlap import measure, replay
from . import policy


class Carry(unittest.TestCase):
    def setUp(self):
        _, self.samples, self.waves = replay.data(measure.HERE / "first")

    def test_only_replace_reference(self):
        self.assertEqual(list(measure.schedule()), measure.ORDER)
        forward = [(work, "last" if mode == "baseline" else mode) for work, mode in measure.ORDER]
        self.assertEqual(list(measure.schedule(carry=True)), forward)
        self.assertEqual(list(measure.schedule(True, True)), forward[::-1])

    def test_tiny_winner_changes(self):
        row = self.samples[9]
        self.assertEqual((row["build"], row["work"]), ("trim", "fixed_tiny"))
        replay.counters([row], [])
        replay.counters([dict(row, build="last")], [], carry=True)
        with self.assertRaisesRegex(ValueError, "release count"):
            replay.counters([row], [], carry=True)
        for i in range(8):
            row[f"released_{i}"] = row[f"last_{i}"]
        replay.counters([row], [], carry=True)
        with self.assertRaisesRegex(ValueError, "release count"):
            replay.counters([dict(row, build="last")], [], carry=True)
        winner = next(i for i in range(8) if row[f"last_{i}"])
        row[f"released_{winner}"] -= 1
        row[f"released_{(winner + 1) % 8}"] += 1
        with self.assertRaisesRegex(ValueError, "release count"):
            replay.counters([row], [], carry=True)

    def test_full_last_and_disabled(self):
        row = self.samples[6]
        for arm in ("last", "trim"):
            replay.counters([dict(row, build=arm)], [], carry=True)
        with self.assertRaisesRegex(ValueError, "release count"):
            replay.counters([dict(row, build="keep", trim=0)], [], carry=True)
        with self.assertRaisesRegex(ValueError, "cleanup mode"):
            replay.counters([dict(row, build="last", trim=0)], [], carry=True)

    def test_atomic_projection(self):
        limit = measure.run.LARGEST
        for wave in self.waves:
            if wave["build"] == "baseline":
                continue
            enabled = wave["build"] == "trim"
            steps = list(policy.steps(wave))
            self.assertEqual(len(steps), 16)
            self.assertEqual([answer.split()[1] for _, answer in steps],
                             ["0"] * 15 + [str(int(enabled))])
            # The eighth grant must preserve a bit set by an earlier refund.
            self.assertEqual(steps[13][1], f"{12 * limit + int(enabled)} 0")
            self.assertEqual(steps[-1][1], f"{16 * limit} {int(enabled)}")
            with patch.dict(wave, free_2=0), self.assertRaisesRegex(ValueError, "projected credit"):
                list(policy.steps(wave))

    def test_pinned_series(self):
        pins = [(folder / "sha256").read_text().strip()
                for folder in (policy.HERE.parent, policy.HERE)]
        series = replay.data(policy.HERE / "first")
        results = replay.verify(*series, *pins, carry=True)
        self.assertEqual([(r["work"], r["build"]) for r in results], list(measure.schedule(carry=True)))
        with self.assertRaisesRegex(ValueError, "start order"):
            replay.verify(*series, *pins)
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            replay.verify(*series, *pins[::-1], carry=True)
        with self.assertRaisesRegex(ValueError, "wrong cleanup mode"):
            series[1][0]["trim"] = 0
            replay.verify(*series, *pins, carry=True)


class Grants(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, lose_bit):
        limit = measure.run.LARGEST
        state = dict.fromkeys(measure.counts.FIELDS, 0)
        active = 0
        pending = False

        class Peer:
            def __init__(self, port):
                self.held = False

            def take(self):
                nonlocal active, pending
                if lose_bit:
                    pending = False
                active += 1
                self.held = True

            def refund(self, size):
                nonlocal active, pending
                if not self.held:
                    raise AssertionError("missing grant")
                self.held = False
                active -= 1
                pending |= size == limit
                state["collected"] += 1
                state["bytes"] += size
                state["slots"] += max(8, size)
                state["refunded"] += 1
                if not active:
                    state["last"] += 1
                    state["released"] += pending
                    pending = False

            async def upload(self, size, total, chunked):
                self.take()
                self.refund(size)

            async def get(self, target, expected):
                if target == b"/free" and int(expected) != (8 - active) * limit:
                    raise AssertionError("wrong free credit")

            def close(self):
                pass

        class Driver:
            def __init__(self, port, seed):
                pass

            async def reserve(self, peer):
                peer.take()

            async def finish(self, peer):
                peer.refund(self.payload)

        async def totals(port):
            return dict(trim=1, **{f"{key}_0": value for key, value in state.items()})

        with (patch.object(policy.run, "Peer", Peer), patch.object(policy, "Chunks", Driver),
              patch.object(policy, "payloads", lambda size=limit: [(size, 0)] * 3),
              patch.object(policy.counts, "totals", totals), patch("builtins.print")):
            await policy.controls(0)

    async def test_intervening_tiny_grant(self):
        await self.exercise(False)
        with self.assertRaisesRegex(ValueError, r"expected \(8, .* 4, 2\), got \(8, .* 4, 1\)"):
            await self.exercise(True)
