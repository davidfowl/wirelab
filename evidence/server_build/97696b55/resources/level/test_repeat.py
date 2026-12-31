"""Replay the retained RC8 upload waves and change one observation at a time."""
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from .repeat import validate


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
