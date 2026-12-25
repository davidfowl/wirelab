"""Check #161 admission boundaries on the baseline and a disposable candidate."""
from pathlib import Path
import tempfile

from tests.server.simulation import listener
from . import variant


def main():
    template = Path(__file__).with_name("Schedule.cs.in").read_text()
    for floor in (100, 300):
        with tempfile.TemporaryDirectory() as directory:
            app = listener.prepare(Path(directory))
            if floor == 300:
                variant.apply(app.parent)
            # Keep the shared fixture and its transport hooks compiled.
            (app / "Directory.Build.props").write_text(
                "<Project><PropertyGroup><StartupObject>Schedule</StartupObject></PropertyGroup></Project>")
            (app / "Schedule.cs").write_text(template.replace("@FLOOR@", str(floor)))
            listener.run(app, 10)


if __name__ == "__main__":
    main()
