"""Three worker spares and a migrating connection's independent continuation."""
import subprocess
import unittest

from . import model


class WorkerBuffers(unittest.TestCase):
    def test_capacity(self):
        subprocess.run(["lean", "-DwarningAsError=true", model.HERE / "WorkerBuffers.lean"],
                       check=True, timeout=30)

    def test_migration(self):
        model.check("safe", module="WorkerBuffers")
        for mode, terms in (
            ("overlap", ('a = "replay"', 'b = "busy"', "sent |-> 1")),
            ("after", ('a = "parked"', 'b = "failed"', "body |-> <<3>>")),
            ("complete", ('a = "done"', "wire = <<6, 7, 8>>", "calls = 1")),
            ("body", ('a = "parked"', "head |-> <<1, 2, 3")),
            ("omit", ('kind = "output"', "head |-> <<1, 2>>")),
            ("reset", ("deadline |-> 18",)),
            ("dirty", ('a = "parked"', 'b = "idle"')),
            ("backup", ("head |-> <<8, 9>>",)),
            ("rx", ("head |-> <<1, 2, 9>>",)),
            ("tx", ("reply |-> <<10, 11>>",)),
            ("error", ('b = "failed"', "rx |-> <<9>>")),
            ("restart", ("wire = <<6, 6, 7, 8>>",)),
            ("again", ("calls = 2",)),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="WorkerBuffers")
