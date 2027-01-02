"""Record what each server does for a request: system calls, processor events, a profile and its memory.

    python3 -B -m bench.scale.collect --go-origin PATH --nginx PATH [--c17 PATH] --out NEW_DIRECTORY

Each server runs every case twice. The first run counts, the second takes a profile. perf slows a
server down, so these speeds are not results. Take those from bench.scale.run on the same machine.
Needs root, perf and tracefs at /sys/kernel/tracing.
"""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import subprocess
import tempfile

from bench.scale import run
from bench.scale.details import Counts, Details, areas, machine, perf


def profile(tool, folder, out):
    """Keep the shares by library and by function. The raw samples are large and hold addresses only."""
    for name, by in (("libraries", "dso"), ("functions", "dso,symbol")):
        report = subprocess.run([tool, "report", "-i", str(folder / "perf.data"), "--stdio", "--no-children", "-g", "none",
                                 "--percent-limit", "0.3", "--sort", by], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
        out.with_name(out.name + f"-{name}.txt").write_text("\n".join(
            re.sub(r"[ -]+$", "", line) for line in report.splitlines() if line.strip() and not line.startswith("#")) + "\n")


class Both:
    """Counts inside Details, and the memory map while the connections are still open."""

    def __init__(self, tool, folder=None):
        self.cheap, self.counts, self.memory = Details(), Counts(tool, folder), {}

    @contextmanager
    def __call__(self, server, client):
        with self.counts(server, client), self.cheap(server, client):
            yield
        for pid in server:
            for name, size in areas(pid).items():
                self.memory[name] = self.memory.get(name, 0) + size


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    run.add_servers(parser)
    parser.add_argument("--out", type=Path, required=True, help="a new directory")
    args = parser.parse_args()
    run.check_servers(parser, args)
    tool = perf()
    if not tool or not Path("/sys/kernel/tracing/events/syscalls").is_dir():
        parser.error("needs perf and /sys/kernel/tracing, both as root")
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as build, (args.out / "counts.jsonl").open("w") as out:
        ready = run.Servers(args, Path(build))
        print(json.dumps(dict(machine=machine(ready.files()))), file=out, flush=True)
        for case in args.case or run.CASES:
            for engine in ready.names():
                folder = Path(build) / "samples"
                folder.mkdir(exist_ok=True)
                seen = Both(tool)
                row = ready.measure(engine, case, 1, args.warmup, seen)
                row.update(details=seen.cheap.result, counts=seen.counts.result, memory_kib=seen.memory)
                print(json.dumps(row), file=out, flush=True)
                seen = Both(tool, folder)
                ready.measure(engine, case, 2, args.warmup, seen)
                profile(tool, folder, args.out / f"{case} {engine}".replace(" ", "-").replace("#", "sharp"))


if __name__ == "__main__":
    main()
