"""Compare the stock, permanent and temporary reply floors on a scripted listener."""
from pathlib import Path
import tempfile

from tests.server.simulation import listener
from ..reply_floor import variant as permanent
from . import variant


def main():
    template = Path(__file__).with_name("Schedule.cs.in").read_text()
    for name, policy in (("stock", None), ("permanent", permanent), ("window", variant)):
        with tempfile.TemporaryDirectory() as folder:
            app = listener.prepare(Path(folder))
            if policy:
                policy.apply(app.parent)
            (app / "Directory.Build.props").write_text(
                "<Project><PropertyGroup><StartupObject>Schedule</StartupObject></PropertyGroup></Project>")
            (app / "Schedule.cs").write_text(template.replace("@POLICY@", name))
            listener.run(app, 10)


if __name__ == "__main__":
    main()
