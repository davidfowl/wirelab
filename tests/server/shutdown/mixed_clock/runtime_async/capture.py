"""Sample the unmodified mixed host's control pipe during response reads."""
import argparse
import json
import os
from pathlib import Path
from unittest.mock import patch

from ..capture import shutdown
from ..decision.affinity import capture as affinity

MIB = 1024 * 1024
MARKS = (8*MIB, 15*MIB, shutdown.LENGTH - MIB//4, shutdown.LENGTH)
PLAN = [(phase, cpu, bool(i % 2) ^ second)
        for phase, cpus in affinity.PLAN.items()
        for i, cpu in enumerate(cpus) for second in (False, True)]


class Reader:
    def __init__(self, reader, pipe, points):
        self.reader, self.pipe, self.points = reader, pipe, points
        self.count = 0
        self.index = 0

    def read(self, size):
        data = self.reader.read(size)
        self.count += len(data)
        if not data or (self.index < len(MARKS) and self.count >= MARKS[self.index]):
            self.points.append(dict(received=self.count, eof=not data,
                                    **affinity.snapshot(self.pipe)))
            self.index += 1
        return data


def run(app, tree=None, graph=None, *, isolated=()):
    # Reuse the existing placements, compiler checks and post-EOF sample.
    stop, pause, prefix = affinity.stop, shutdown.pause, shutdown.body_prefix
    plan = iter([PLAN[i - 1] for i in isolated] if isolated else PLAN)

    def paired(app, client, server, jobs):
        _, _, sampled = next(plan)
        points = {}

        def barrier(proc, *args):
            nonlocal pipe
            pause(proc, *args)
            pipe = proc.stdout

        def body(reader, expire, fill=b"w"):
            if sampled and fill in (b"2", b"3"):
                reader = Reader(reader, pipe, points.setdefault(fill.decode(), []))
            return prefix(reader, expire, fill)

        def plain(app, mode):
            return dict(verdict=shutdown.schedule(["dotnet", str(app), "--shutdown"],
                                                  "mixed", True, resume=[2, 3]))

        pipe = None
        with (patch.object(affinity, "observe", plain), patch.object(shutdown, "pause", barrier),
              patch.object(shutdown, "body_prefix", body)):
            row = stop(app, client, server, jobs)
        return dict(sampled=sampled, points=points, traced=False, **row)

    if isolated:
        original = os.sched_getaffinity(0)
        cpus = sorted(original)[:2]
        passed = True
        try:
            for i in isolated:
                client = PLAN[i - 1][1]
                row = paired(app, cpus[client], cpus[1-client], {})
                binaries = dict(checks=affinity.digest(app), library=affinity.digest(app.with_name("Http11.dll")))
                affinity.emit(dict(binaries=binaries, **row))
                passed &= "error" not in row["verdict"]
        finally:
            os.sched_setaffinity(0, original)
        return passed

    cpus = {p: tuple(c for phase, c, _ in PLAN if phase == p) for p in affinity.PLAN}
    with patch.object(affinity, "PLAN", cpus), patch.object(affinity, "stop", paired):
        return affinity.run(app, tree, graph)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--default-gc", action="store_true",
                        help="reproduce the first diagnostic built without Directory.Build.props")
    parser.add_argument("app", type=Path)
    parser.add_argument("--isolated", action="store_true", help="repeat missed placements without compilers")
    parser.add_argument("tree", type=Path, nargs="?")
    parser.add_argument("graph", type=Path, nargs="?")
    args = parser.parse_args()
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(os.sched_getaffinity(0)) < 2:
        parser.error("use DOTNET_PROCESSOR_COUNT=2 and at least two CPUs")
    properties = json.loads(args.app.with_suffix(".runtimeconfig.json").read_text())["runtimeOptions"]
    expected = None if args.default_gc else True
    if properties["configProperties"].get("System.GC.Server") is not expected:
        parser.error("unexpected server GC setting in runtimeconfig")
    if args.isolated:
        if args.tree or args.graph:
            parser.error("omit build inputs for the isolated repeat")
        passed = run(args.app.resolve(), isolated=(12,) if args.default_gc else (7, 11))
    else:
        if not args.tree or not args.graph:
            parser.error("expected a fresh build tree and graph")
        passed = run(args.app.resolve(), args.tree.resolve(), json.loads(args.graph.read_text()))
    raise SystemExit(int(not passed))
