"""Check C pool sizing and both Linux process accounting paths."""
from pathlib import Path
import unittest
from unittest.mock import patch

from bench.scale import run


class Scale(unittest.TestCase):
    def test_slots(self):
        for connections, expected in [(4, 512), (1000, 1024)]:
            cmd = ["listener", "--scale", "18128"]
            self.assertEqual(run.command("C17", cmd, None, connections), [*cmd, str(expected)])

    def test_processes(self):
        with patch.object(Path, "read_text", return_value="11 12\n"):
            self.assertEqual(run.processes(10), [10, 11, 12])
        statuses = [Path(f"/proc/{pid}/status") for pid in (11, 12, 13, 14)]
        with (patch.object(Path, "stat"),
              patch.object(Path, "glob", return_value=statuses),
              patch.object(Path, "read_text", side_effect=[
                  FileNotFoundError(), "PPid:\t10\n", "PPid:\t10\n",
                  "PPid:\t100\n", ProcessLookupError()])):
            self.assertEqual(run.processes(10), [10, 11, 12])
