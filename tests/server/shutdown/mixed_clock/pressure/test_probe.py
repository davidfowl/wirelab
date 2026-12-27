"""The final decision must be observed on the write that produced the sample."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ..decision.capture import instrument_copy
from ..probe import build


class Probe(unittest.TestCase):
    def test_probe_follows_the_sampled_send(self):
        # A class-ending anchor moved the check into the two-buffer overload.
        # Inspect the generated sources without invoking the SDK in this test.
        with TemporaryDirectory() as tmp, patch.object(subprocess, "run"):
            build(Path(tmp), instrument_copy=instrument_copy)
            text = Path(tmp, "src/csharp/HttpResponseBody.cs").read_text()
        _, send = text.split("await MixedClock.Transport(")
        sampled, other = send.split("internal async ValueTask WriteAsync(WatchedStream")
        self.assertLess(sampled.index("decision.Enter(Token)"), sampled.index("Check();"))
        self.assertLess(sampled.index("Check();"), sampled.index("decision.Leave(passed)"))
        self.assertNotIn("decision.Enter(Token)", other)
