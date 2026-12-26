"""Deliberately break the disposable watcher and require specific schedule failures."""
from pathlib import Path
import tempfile

from tests.server.simulation import listener
from .run import busy_probe, variant

# Start with a clean candidate for each alteration. Fail if a test stops
# at a different schedule or if compilation itself fails.
CHANGES = (
    ("CloseLongestIdle() ? 10 : IntervalMs", "CloseLongestIdle() ? 100 : IntervalMs",
     "short burst size=2 00:00:00.1100000: expected 2 retired"),
    ("delay = IntervalMs;\n                // A readable listener", "// A readable listener",
     "short negative size=2 00:00:00.1200000: expected 1 retired"),
    ("long latest = stamps.Now() - IntervalMs;", "long latest = stamps.Now() - 99;",
     "short age99 size=2 00:00:00.1100000: expected 1 retired"),
    ("if (since == Slot.Retiring) return false;", "",
     "short drain size=2 00:00:00.1100000: expected 1 retired"),
)


def main():
    template = Path(__file__).with_name("Schedule.cs.in").read_text()
    with tempfile.TemporaryDirectory() as folder:
        app = listener.prepare(Path(folder))
        path = app.parent / "IdleSlots.cs"
        variant(path)
        original = path.read_text()
        (app / "Directory.Build.props").write_text(
            "<Project><PropertyGroup><StartupObject>Schedule</StartupObject></PropertyGroup></Project>")
        schedule = app / "Schedule.cs"
        schedule.write_text(template.replace("@ARM@", "short"))
        busy_probe.instrument(schedule, [("static void Main()", """static int Main()
    {
        try { CheckAll(); return 0; }
        catch (InvalidDataException ex) { Console.Error.WriteLine(ex.Message); return 1; }
    }

    static void CheckAll()""")])
        listener.run(app, 16)
        for before, after, failure in CHANGES:
            path.write_text(original)
            busy_probe.instrument(path, [(before, after)])
            listener.run(app, 16, failure)


if __name__ == "__main__":
    main()
