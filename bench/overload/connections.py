"""Control for the cost of reconnecting. Both requests get a 200 on a fixed listener."""
import argparse
import asyncio
import csv
from pathlib import Path

from . import load, run, sample

CLOSE = load.REQUEST[:-2] + b"Connection: close\r\n\r\n"


async def group(pid, request, rate, seconds):
    buckets = [load.Bucket("control", rate // run.PER_SECOND) for _ in range(seconds * run.PER_SECOND)]
    begin = sample.read(pid)
    await asyncio.gather(*(load.drive(run.PORT, lane, begin.time_ns, buckets, run.INTERVAL, request)
                           for lane in range(load.LANES)))
    end = sample.read(pid)
    counts = load.summary(buckets)
    if counts["refused"] or (request == CLOSE and counts["closing_200"] != counts["successful"]):
        raise ValueError("expected fixed admission and requested closure")
    return dict(scheduled_per_s=rate, **counts, cpu_ns=end.cpu_ns - begin.cpu_ns,
                elapsed_ns=end.time_ns - begin.time_ns, end_rss_bytes=end.rss_bytes)


async def control(server):
    artifacts = run.identity(server)
    proc = await asyncio.create_subprocess_exec(*run.PROGRAMS[server], "fixed",
                                                stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE)
    try:
        if await asyncio.wait_for(proc.stdout.readline(), 10) != b"ready\n":
            raise ValueError("fixed listener failed to start")
        await group(proc.pid, load.REQUEST, 200, 2)
        for i, request in enumerate((load.REQUEST, CLOSE, CLOSE, load.REQUEST), 1):
            for rate in (4800, 200):
                await asyncio.sleep(.25)
                yield dict(server=server, visit=i, close=request == CLOSE,
                           **await group(proc.pid, request, rate, 2))
        proc.stdin.close()
        if await asyncio.wait_for(proc.wait(), 5) != 0 or run.identity(server) != artifacts:
            raise ValueError("exit or identity mismatch")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def main(output):
    with output.open("x", newline="") as f:
        writer = None
        for name in run.DEFAULT_SERVERS:
            async for row in control(name):
                if writer is None:
                    writer = csv.DictWriter(f, row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                f.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    asyncio.run(main(parser.parse_args().output))
