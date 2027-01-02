"""Replay the retained RC8 upload waves and change one observation at a time."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from .. import check
from .repeat import validate


class Closing(TestCase):
    """The server closes its descriptor just after the connection leaves the TCP table (#4)."""
    def read(self, *walks, held=0):
        # The last walk repeats. Each reading takes 100 ms. No test sleeps.
        walks, clock = list(walks), iter(range(0, 10 * check.resources.SECOND, check.resources.SECOND // 10))
        taken = []

        def walk(pid, port, *, socket_fds):
            active, inodes = walks.pop(0) if len(walks) > 1 else walks[0]
            socket_fds.update({str(i): inode for i, inode in enumerate(inodes)})
            taken.append(inodes)
            return dict(active=active, queued=0, pending_bytes=0, sockets=len(inodes))

        async def pause(seconds):
            pass

        with (patch.object(check.sockets, "snapshot", walk), patch.object(check, "monotonic_ns", lambda: next(clock)),
              patch.object(check.asyncio, "sleep", pause)):
            _, state = asyncio.run(check.snapshot(1, 2, held, {10, 11}))
        return state["sockets"], len(taken)

    def test_waits_for_a_descriptor_that_is_being_closed(self):
        self.assertEqual(self.read((1, [10, 11, 20]), (0, [10, 11, 20]), (0, [10, 11])), (2, 3))

    def test_counts_every_descriptor_of_a_socket(self):
        uploads = [20, 20, 21, 21]
        closing = (2, [10, 11, *uploads, 30, 30])
        self.assertEqual(self.read(closing, (2, [10, 11, *uploads]), held=2), (6, 2))

    def test_a_descriptor_that_stays_is_reported(self):
        sockets, readings = self.read((0, [10, 11, 20]))
        self.assertEqual((sockets, readings), (3, 11))


class Repeat(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(Path(__file__).with_name("dotnet.json").read_text())

    def test_retained_run_misses_thread_recovery(self):
        with self.assertRaisesRegex(ValueError, "^quiet threads$"):
            validate(self.record)

    def test_idle_interval_cannot_erase_a_missed_socket_or_thread_check(self):
        row = json.loads(Path(__file__).with_name("tail.json").read_text())
        with self.assertRaisesRegex(ValueError, "^ready connections$"):
            validate(row)
        sample = row["waves"][5]["samples"][0]
        self.assertEqual(sample["sockets"], 3)
        with patch.dict(sample, sockets=2), self.assertRaisesRegex(ValueError, "^quiet threads$"):
            validate(row)
        self.assertEqual(len(row["tail"]), 90)
        self.assertGreaterEqual(row["tail"][-1]["elapsed_ns"], 90_000_000_000)
        self.assertEqual({x["sockets"] for x in row["tail"]}, {2})
        self.assertEqual({(x["threads"], x["pool_workers"]) for x in row["tail"][17:]}, {(16, 1)})

    def control(self):
        # Isolate the other checks from the recorded thread recovery miss.
        row = deepcopy(self.record)
        for wave in row["waves"]:
            wave["threads"] = row["waves"][0]["threads"]
        validate(row)
        return row

    def test_each_wave_must_recover(self):
        row = self.control()
        self.assertEqual(len(row["waves"]), 20)
        wave = row["waves"][8]
        for sample in wave["samples"]:
            with self.subTest(stage=sample["stage"]), patch.dict(sample, free=sample["free"] + 1):
                with self.assertRaises(ValueError):
                    validate(row)
        for change in (dict(finished=7), dict(refusal=[200]), dict(recovery_ns=5_000_000_001),
                       dict(idle_ns=1_999_999_999), dict(sockets=wave["sockets"] + 1),
                       dict(hwm_kib=176 * 1024 + 1)):
            with self.subTest(change=change), patch.dict(wave, change), self.assertRaises(ValueError):
                validate(row)
        with patch.dict(wave["samples"][1], hwm_kib=176 * 1024 + 1), self.assertRaises(ValueError):
            validate(row)

    def test_one_missing_marker_or_misclassified_exchange(self):
        row = self.control()
        # Duplicate one ordinal without changing the number of log rows.
        lines = row["attempt_log"].splitlines(keepends=True)
        self.assertEqual([int(line.split()[0]) for line in lines], list(range(1, 41)))
        lines[19] = lines[18]
        with patch.dict(row, attempt_log="".join(lines)), self.assertRaises(ValueError):
            validate(row)
        with patch.dict(row["outcomes"], TransportFailed=19, Overloaded=21), self.assertRaises(ValueError):
            validate(row)
        with patch.dict(row, drained=False), self.assertRaises(ValueError):
            validate(row)

    def test_quiet_growth_and_persistent_threads(self):
        row = self.control()
        waves = row["waves"]
        baseline = waves[0]["threads"]
        # Synthetic boundary values. Put both peaks away from the endpoints.
        for wave in waves:
            wave["quiet_kib"] = 49_000
        waves[6]["quiet_kib"] = 50_000
        waves[14]["quiet_kib"] = 55_000
        for wave in waves[11:13]:
            wave["threads"] += 5
        waves[13]["threads"] += 4
        validate(row)
        with patch.dict(waves[14], quiet_kib=55_001), self.assertRaises(ValueError):
            validate(row)
        with patch.dict(waves[13], threads=baseline + 5), self.assertRaises(ValueError):
            validate(row)
