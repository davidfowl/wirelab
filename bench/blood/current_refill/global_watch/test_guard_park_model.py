"""Challenge first-zero parking across publication, retake and close."""
from hashlib import sha256
import os
from pathlib import Path
from shutil import copy
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import model


class GuardPark(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="GuardPark")
        for mode, terms in (
            ("delayed", ('phase = "poll"', "since = 2", 'notice = <<"ring", "done">>', "bell = FALSE")),
            ("sticky", ('phase = "armed"', "since = 1", "bell = TRUE")),
            ("closing", ('phase = "poll"', "over = TRUE", "closing = TRUE")),
            ("recheck", ('phase = "reset"', "asleep = TRUE", "over = TRUE", "bell = FALSE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="GuardPark")

    def test_missed_wakes(self):
        for mode, detail in (("late", "since = 1"), ("skip", "since = 1"),
                             ("pulse", "since = 1"), ("pulseClose", "over = TRUE"),
                             ("noClose", "over = TRUE"),
                             ("stale", "since = 2")):
            with self.subTest(mode=mode):
                model.check(mode, 'phase = "poll"', "bell = FALSE", detail, module="GuardPark")

    def test_progress(self):
        # model.check runs safety only. Add weak fairness for this property.
        jar = Path(os.environ.get("TLC_JAR", "../scratch/tla2tools.jar")).resolve()
        self.assertEqual(sha256(jar.read_bytes()).hexdigest(), model.PIN)
        for mode in ("safe", "unfair"):
            with self.subTest(mode=mode), TemporaryDirectory() as tmp:
                copy(model.HERE / "GuardPark.tla", tmp)
                Path(tmp, "GuardPark.cfg").write_text(
                    f'SPECIFICATION Spec\nCONSTANT Mode = "{mode}"\nPROPERTY Progress\n')
                result = subprocess.run([
                    "java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                    f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                    "-fp", "0", "-seed", "1", "GuardPark",
                ], cwd=tmp, capture_output=True, text=True, timeout=60)
                log = result.stdout
                if mode == "safe":
                    self.assertEqual(result.returncode, 0, log[-900:])
                    self.assertIn("No error has been found", log)
                else:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Temporal properties were violated", log, log[-900:])
                    self.assertIn("Stuttering", log, log[-900:])
