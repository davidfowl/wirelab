"""Instrument the same echo handlers in a separate, untimed pass."""
import argparse
import csv
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from bench.representations.once import alloc, run
from .build import configure
from .run import workload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("builds", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    workload()
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["engine", "build", "case", "repeat", "bytes_per_exchange"])
    for version, root in [("before", args.baseline), ("after", Path.cwd())]:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            for file in ("examples/csharp/Program.cs", "examples/blood/main.blood", "src/rattle/examples/hello.rs"):
                (work / file).parent.mkdir(parents=True)
                shutil.copyfile(root / file, work / file)
            configure(work, version == "after")
            for engine in ["rust", "csharp"]:
                folder = work / engine
                folder.mkdir()
                cmd = alloc.build(work, args.builds / version, folder, engine)
                for case in run.CASES:
                    for repeat in range(2):
                        with (folder / "result").open("w+b") as log:
                            env = dict(os.environ, DOTNET_TieredCompilation="0")
                            with run.server([*cmd, str(run.PORT)], run.PORT, env=env, stderr=log):
                                run.drive(case, 81)
                            log.seek(0)
                            count = int(log.read())
                        out.writerow([engine, version, case, repeat, round(count/4096, 2)])


if __name__ == "__main__":
    main()
