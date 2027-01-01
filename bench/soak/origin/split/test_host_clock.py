"""Clock observations need no elevated permissions or physical PTP device here."""
from io import BytesIO
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import host_clock, witness


class HostClock(TestCase):
    def test_linux_dynamic_clock_and_bracket(self):
        with patch.object(host_clock.os, "open", return_value=7) as opened, \
             patch.object(host_clock.os, "close") as closed, \
             patch.object(host_clock, "synchronized", return_value=True), \
             patch.object(Path, "read_text", return_value="tsc\n"), \
             patch.object(host_clock.time, "monotonic_ns", side_effect=[10, 17]), \
             patch.object(host_clock.time, "clock_gettime_ns", side_effect=[42, 9000]) as read:
            row = host_clock.snapshot("driver", "after")
        opened.assert_called_once_with("/dev/ptp_hyperv", host_clock.os.O_RDONLY)
        closed.assert_called_once_with(7)
        self.assertEqual([call.args for call in read.call_args_list], [(host_clock.time.CLOCK_MONOTONIC_RAW,), (-61,)])
        self.assertEqual((row["monotonic_before_ns"], row["monotonic_after_ns"]), (10, 17))
        self.assertEqual((row["source"], row["raw_ns"], row["ptp_ns"]), ("tsc", 42, 9000))

    def test_unavailable_inputs_are_never_replaced(self):
        with patch.object(host_clock.os, "open", side_effect=PermissionError), \
             patch.object(Path, "read_text", side_effect=FileNotFoundError), \
             patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("timedatectl", 1)), \
             patch.object(host_clock.time, "clock_gettime_ns", side_effect=OSError) as read:
            row = host_clock.snapshot("origin", "before")
        read.assert_called_once_with(host_clock.time.CLOCK_MONOTONIC_RAW)
        for key in ("synchronized", "source", "raw_ns", "ptp_ns"):
            self.assertIsNone(row[key])

    def test_sync_unknown_is_distinct_from_no(self):
        for output, expected in ((b"yes\n", True), (b"no\n", False), (b"unknown", None)):
            with patch.object(subprocess, "run") as run:
                run.return_value.stdout = output
                self.assertIs(host_clock.synchronized(), expected)

    def test_deadline_during_observation_stops_before_pair(self):
        def expire(*args, **kwargs):
            signal.raise_signal(signal.SIGALRM)

        previous = signal.getsignal(signal.SIGALRM)
        with TemporaryDirectory() as folder, patch.object(subprocess, "run", side_effect=expire), \
             patch.object(subprocess, "Popen") as pair, self.assertRaisesRegex(ValueError, "stream stalled"):
            witness.capture(Path(folder), "f" * 40, BytesIO(), BytesIO(), [])
        pair.assert_not_called()
        self.assertEqual(signal.getsignal(signal.SIGALRM), previous)
