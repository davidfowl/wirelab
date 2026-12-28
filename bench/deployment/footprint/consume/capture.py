"""Compare two identical buffered controls and incremental upload validation."""
import argparse
import json
import os
from pathlib import Path
import resource

from bench.library import memory
from ..credit import capture as credit
from ..credit.capture import MIB, WAVES, builds, quota, require

HERE = Path(__file__).resolve().parent
BIN = HERE / "bin/Release/net11.0"
MODES = {"A": "buffered", "B": "buffered", "S": "streaming"}


def schedule():
    # Each mode label occupies every launch position within each workload.
    cases = [(MIB, "fixed"), (16 * MIB, "chunked"), (MIB, "chunked"), (16 * MIB, "fixed")]
    for batch, order in enumerate(("ABS", "BSA", "SAB"), 1):
        for size, encoding in cases:
            for label in order:
                yield batch, size, encoding, label
        cases.reverse()


def launch(size, encoding, mode):
    waves = []
    with credit.session(size, BIN, mode) as (proc, ids, clock):
        for _ in range(WAVES):
            wave = credit.wave(proc, ids, clock, size, encoding, prefix="/upload?")
            wave["peak_rss_kib"] = memory(proc.pid, "status", "VmHWM")
            waves.append(wave)
    return waves


def capture(path):
    credit.placement()
    pins = builds(BIN)
    with path.open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for batch, size, encoding, label in schedule():
            quota()
            print(batch, size, encoding, label, flush=True)
            row = dict(batch=batch, size=size, encoding=encoding, label=label, mode=MODES[label])
            try:
                row["waves"] = launch(size, encoding, row["mode"])
                quota()
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
        require(builds(BIN) == pins, "build changed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    capture(parser.parse_args().path)
