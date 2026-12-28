"""Pause after wave two. The listener, pool and process stay alive."""
import argparse
import json
import os
from pathlib import Path
import resource
import time

from .. import capture as parent
from ..capture import BIN, MIB, base, builds, command, quota, require, retained

HERE = Path(__file__).resolve().parent
SECOND = 1_000_000_000
SIZE = 16 * MIB


def schedule():
    for batch, order in enumerate((("fixed", "chunked"), ("chunked", "fixed")), 1):
        for encoding in order:
            yield batch, SIZE, encoding


def launch(folder, size, encoding):
    with parent.session(size, folder) as (proc, ids, clock):
        marks, samples = [], {}
        origin = None

        def mark(name, point=None):
            nonlocal origin
            if point is None:
                point = command(proc, "sample")
                point.update(cpu_ns=clock(), pss=base.pss(ids))
                samples[name] = point
            now = time.monotonic_ns()
            if name == "drained":
                origin = now
            marks.append([name, point["free"], now - origin])

        def pause(phase, point):
            if phase == "drained":
                mark("drained")
            elif phase == "quiet":
                mark("first", point)

        def resume(phase, point):
            if phase == "initial":
                mark("resumed", point)
            elif phase == "heads":
                mark("occupied", point)
            elif phase == "returned":
                mark("recovered", point)

        args = proc, ids, clock, size, encoding
        waves = [parent.wave(*args), parent.wave(*args, observe=pause)]
        # The observation clock starts after the socket census.
        # No client traffic or explicit collection during this interval.
        for seconds, name in ((5, "middle"), (15, "last")):
            remaining = origin + seconds * SECOND - time.monotonic_ns()
            if remaining > 0:
                time.sleep(remaining / SECOND)
            mark(name)
        retained.drained(ids)
        waves.extend([parent.wave(*args, observe=resume), parent.wave(*args)])
        require(base.identity(proc.pid) == ids, "listener identity")
    return dict(waves=waves, idle=marks, samples=samples)


def capture(path, observer):
    parent.placement()
    pins = builds(observer or BIN)
    with path.open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for batch, size, encoding in schedule():
            quota()
            print(batch, encoding, flush=True)
            row = dict(batch=batch, size=size, encoding=encoding)
            try:
                row.update(launch(observer or BIN, size, encoding))
                quota()
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
        require(builds(observer or BIN) == pins, "build changed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--observer", type=Path)
    args = parser.parse_args()
    capture(args.path, args.observer)
