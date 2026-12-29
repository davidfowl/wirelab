"""Which traffic makes Blood's quiet memory grow, and is that memory in use?

python3 tools/netns.py python3 -m bench.soak.pools.run KIND POOLS PERIODS
KIND is a lane of bench.soak.run, or "all". POOLS is "default" or "one" (MALLOC_ARENA_MAX=1).
Build the counter first: gcc -O2 -shared -fPIC -o bench/soak/pools/count.so bench/soak/pools/count.c
"""
import asyncio
import collections
import csv
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time

from bench.soak import run as soak

LANES = {"steady": 20, "resets": 32, "slow": 24, "stalled": 24, "burst": 1}


class Traffic(soak.Traffic):
    kind = "all"

    async def run(self, seconds):
        if self.kind == "all":
            return await super().run(seconds)
        until = time.monotonic() + seconds
        await asyncio.gather(*(getattr(self, self.kind)(until) for _ in range(LANES[self.kind])))


def areas(pid):
    """Resident KiB of each area, with its size, whether it maps a file and whether a guard page comes first."""
    guard = False
    for area in re.split(r"(?m)^(?=[0-9a-f]+-[0-9a-f]+ )", Path(f"/proc/{pid}/smaps").read_text())[1:]:
        head = area.split("\n", 1)[0].split()
        low, high = (int(x, 16) for x in head[0].split("-"))
        yield high - low, len(head) > 5 and head[5].startswith("/"), guard, int(re.search(r"(?m)^Rss:\s+(\d+)", area)[1])
        guard = head[1].startswith("---")


def main(kind, pools, periods):
    Traffic.kind = kind
    counter = Path(__file__).with_name("count.so").resolve(strict=True)
    with tempfile.NamedTemporaryFile() as counts, socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
        free.close()
        env = dict(os.environ, LD_PRELOAD=str(counter), COUNT_FILE=counts.name)
        if pools == "one":
            env["MALLOC_ARENA_MAX"] = "1"
        proc = subprocess.Popen([*soak.SERVERS["Blood"], str(port), str(soak.WORKERS), str(soak.BUDGET)],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env=env)
        try:
            time.sleep(1)
            guarded = collections.Counter(size for size, _, guard, _ in areas(proc.pid) if guard)
            stacks = {size for size, count in guarded.items() if count >= soak.WORKERS // 2}
            out = csv.writer(sys.stdout, lineterminator="\n")
            out.writerow("traffic pools period resident_kib file_kib stack_kib other_kib live_blocks live_kib".split())
            for period in range(periods):
                asyncio.run(Traffic(port, period).run(8))
                soak.quiet(proc.pid, port, None)
                held = collections.Counter()
                for size, file, guard, kib in areas(proc.pid):
                    held["file" if file else "stack" if guard and size in stacks else "other"] += kib
                live = struct.unpack("128q", Path(counts.name).read_bytes()[:1024])
                out.writerow([kind, pools, period, held.total(), held["file"], held["stack"], held["other"],
                              sum(live[0::2]), sum(live[1::2]) // 1024])
                sys.stdout.flush()
        finally:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]))
