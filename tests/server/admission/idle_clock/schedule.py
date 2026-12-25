"""Replay the same one-slot listener schedules before and after #172."""
from pathlib import Path
import subprocess
import tempfile

from tests.server.simulation import listener


def check(legacy):
    with tempfile.TemporaryDirectory() as folder:
        app = listener.prepare(Path(folder))
        if legacy:
            old = subprocess.check_output(
                ["git", "show", "9f07f5f:src/csharp/IdleSlots.cs"], cwd=listener.ROOT, text=True)
            (app.parent / "IdleSlots.cs").write_text("using Socket = Simulation.ScriptedSocket;\n" + old)
        (app / "Directory.Build.props").write_text(
            "<Project><PropertyGroup><StartupObject>Schedule</StartupObject></PropertyGroup></Project>")
        template = Path(__file__).with_name("Schedule.cs.in").read_text()
        (app / "Schedule.cs").write_text(template.replace("@LEGACY@", str(legacy).lower()))
        listener.run(app, 14)


if __name__ == "__main__":
    check(True)
    check(False)
