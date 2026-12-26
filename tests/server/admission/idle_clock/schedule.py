"""Replay the same one-slot listener schedules before and after #172."""
from pathlib import Path
import subprocess
import tempfile

from tests.server.admission.probe import instrument
from tests.server.simulation import listener


def check(legacy):
    with tempfile.TemporaryDirectory() as folder:
        app = listener.prepare(Path(folder))
        if legacy:
            old = subprocess.check_output(
                ["git", "show", "1cb40e6:src/csharp/IdleSlots.cs"], cwd=listener.ROOT, text=True)
            (app.parent / "IdleSlots.cs").write_text("using Socket = Simulation.ScriptedSocket;\n" + old)
            # That revision only knows how to close an idle connection (#264).
            instrument(app.parent / "Server.cs", [("idleSlot?.HandOver() == true", "false")])
        (app / "Directory.Build.props").write_text(
            "<Project><PropertyGroup><StartupObject>Schedule</StartupObject></PropertyGroup></Project>")
        template = Path(__file__).with_name("Schedule.cs.in").read_text()
        (app / "Schedule.cs").write_text(template.replace("@LEGACY@", str(legacy).lower()))
        listener.run(app, 15)
        if not legacy:
            # An empty eligibility range cannot be represented by a zero
            # cutoff. The first sample can have a legitimate stamp of zero.
            instrument(app.parent / "IdleSlots.cs", [
                ("long now = stamps.Now();\n        long latest",
                 "long now = Math.Max(IntervalMs, stamps.Now());\n        long latest"),
            ])
            listener.run(app, 15, "1001 Hz, origin 0, reply 0 ms, late queue False, "
                                  "00:00:00.1000000: early retirement or admission")


if __name__ == "__main__":
    check(True)
    check(False)
