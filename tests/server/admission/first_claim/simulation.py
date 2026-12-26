"""Replay the first-claim schedules with scripted sockets and a manual clock."""
from pathlib import Path
import tempfile

from tests.server.simulation import listener
from .run import ARMS, variant


def main():
    template = Path(__file__).with_name("Schedule.cs.in").read_text()
    for arm in ARMS:
        with tempfile.TemporaryDirectory() as folder:
            app = listener.prepare(Path(folder))
            if arm == "first":
                variant(app.parent / "IdleSlots.cs")
            (app / "Directory.Build.props").write_text(
                "<Project><PropertyGroup><StartupObject>Schedule</StartupObject></PropertyGroup></Project>")
            (app / "Schedule.cs").write_text(template.replace("@ARM@", arm))
            listener.run(app, 5)


if __name__ == "__main__":
    main()
