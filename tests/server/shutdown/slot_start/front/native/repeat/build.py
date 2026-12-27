"""Use the same listener in a loop. Keep all serialization after both queues."""
from pathlib import Path
import sys

from ..build import instrument, prepare, publish


def prepare_batch(folder):
    host = prepare(folder)
    file = host / "Program.cs"
    source = file.read_text()
    start = source.index("int queued =")
    end = source.index("Window Serve(int count)")
    batch = Path(__file__).with_name("Batch.cs.in").read_text()
    file.write_text(source[:start] + batch + "\n" + source[end:])
    instrument(host / "Archive.cs", [
        ("record Report(Window? prep, Window target, long cpu, long allocated, long rss, long peak,",
         """record Batch(int queued, Window[] warmups, Window[] measured, long cpu,
             long allocated, long rss, long peak);
record Report(List<Batch> batches,"""),
    ])
    return host


def build(folder):
    publish(folder, prepare_batch(folder))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
