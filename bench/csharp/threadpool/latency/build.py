"""Build the unchanged 8 KiB reader and the earlier instrumented copy."""
from pathlib import Path
import sys

from ...idle_buffers.build import build_probe
from ...idle_buffers.capacity.build import HERE, build_client
from ...idle_buffers.input.adaptive.latency import build, client


def prepare(work):
    plain = work / "plain"
    build_client(plain)
    build_probe(plain / "stock", [HERE / "Program.cs.in", HERE / "Boundary.cs.in"], [])
    # The earlier builder emits two variants. Only stock runs in this experiment.
    timed = work / "timed"
    build.build(timed)
    client.build_client(timed)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve())
