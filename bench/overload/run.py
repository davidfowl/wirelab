"""Compare live overload feedback with fixed admission. Run under tools/netns.py."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import platform
from time import monotonic_ns

from . import load, sample, vacancy

HERE = Path(__file__).resolve().parent
PORT = 18761
INTERVAL = 200_000_000
LIFETIME = 600_000_000
PER_SECOND = load.SECOND // INTERVAL
BLOOD = HERE / "blood/listener"
CSHARP = HERE / "csharp/bin/Release/net11.0/Listener.dll"
PROGRAMS = {"blood": [BLOOD], "csharp": ["dotnet", CSHARP]}


def identity(name):
    files = [PROGRAMS[name][-1]]
    if name == "csharp":
        files.append(CSHARP.with_name("Http11.dll"))
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def schedule(options):
    for phase, seconds, rate in [
        ("warmup", 2, options.normal), ("ordinary", 2, options.normal),
        ("burst", 2, options.high), ("sustained", options.seconds, options.high),
        ("silent", 2, options.high), ("restored", 2, options.high),
        ("recovery", 4, options.normal),
    ]:
        for _ in range(seconds * PER_SECOND):
            yield load.Bucket(phase, rate // PER_SECOND)


async def command(proc, pair):
    data = b"missing\n" if pair is None else b"pair %d %d\n" % pair
    proc.stdin.write(data)
    await proc.stdin.drain()
    if await asyncio.wait_for(proc.stdout.readline(), 2) != data:
        raise ValueError("publication not acknowledged")


async def observe(proc, options, initial, buckets):
    previous = initial
    rows = []
    for idx, item in enumerate(buckets, 1):
        due = initial.time_ns + INTERVAL * idx
        await asyncio.sleep(max(0, due - monotonic_ns()) / load.SECOND)
        try:
            current = sample.read(proc.pid)
        except (OSError, ValueError, IndexError):
            current = None
        pair = sample.normalize(previous, current, options.millicores, options.mib << 20, LIFETIME)
        # Stop publishing throughout the silent period, including its leading edge.
        silent = idx < len(buckets) and buckets[idx].phase == "silent"
        if not silent:
            await command(proc, pair)
        rows.append(dict(phase=item.phase, counters=current, pressure=pair, silent=silent,
                         observed_us=(monotonic_ns() - initial.time_ns) // 1000))
        previous = current
    return rows


def recovery(buckets):
    # First three complete normal-rate windows with no loss or forced close.
    streak = 0
    recovery_start = None
    for i, b in enumerate(buckets):
        if b.phase != "recovery":
            continue
        if recovery_start is None:
            recovery_start = i
        ok = b.outcomes["success"] == b.offered and not b.outcomes["closing"]
        streak = streak + 1 if ok else 0
        if streak == 3:
            return (i + 1 - recovery_start) * INTERVAL // 1_000_000
    return None


async def trial(name, mode, options):
    artifacts = identity(name)
    proc = await asyncio.create_subprocess_exec(*PROGRAMS[name], mode,
                                                stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE)
    try:
        if await asyncio.wait_for(proc.stdout.readline(), 10) != b"ready\n":
            raise ValueError("listener failed to start")
        queue = await asyncio.to_thread(vacancy.measure, PORT)
        buckets = list(schedule(options))
        initial = sample.read(proc.pid)
        jobs = [load.drive(PORT, i, initial.time_ns, buckets, INTERVAL) for i in range(load.LANES)]
        rows, *_ = await asyncio.gather(observe(proc, options, initial, buckets), *jobs)
        elapsed = monotonic_ns() - initial.time_ns
        proc.stdin.close()
        if await asyncio.wait_for(proc.wait(), 5) != 0 or await proc.stdout.read():
            raise ValueError("unclean server exit")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if identity(name) != artifacts:
        raise ValueError("benchmark build changed")
    for row, bucket in zip(rows, buckets, strict=True):
        row.update(load.summary([bucket]))
    groups = {p: load.summary([b for b in buckets if b.phase == p])
              for p in dict.fromkeys(b.phase for b in buckets)}
    return dict(server=name, mode=mode, artifacts=artifacts, queue=queue, elapsed_ns=elapsed,
                initial=initial, recovery_ms=recovery(buckets), groups=groups, windows=rows)


async def main(options):
    with options.output.open("x") as output:
        for number in range(options.rounds):
            servers = options.servers if number % 2 == 0 else reversed(options.servers)
            for name in servers:
                modes = ["fixed", "adaptive"]
                if number % 2:
                    modes.reverse()
                for mode in modes:
                    result = await trial(name, mode, options)
                    result.update(round=number + 1, linux=platform.release(), interval_ns=INTERVAL,
                                  millicores=options.millicores, mib=options.mib)
                    output.write(json.dumps(result, separators=(",", ":")) + "\n")
                    output.flush()
                    print(number + 1, name, mode, result["groups"]["sustained"], result["recovery_ms"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--servers", choices=PROGRAMS, nargs="+", default=list(PROGRAMS))
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seconds", type=int, default=15)
    parser.add_argument("--normal", type=int, default=200)
    parser.add_argument("--high", type=int, default=4800)
    parser.add_argument("--millicores", type=int, default=200)
    parser.add_argument("--mib", type=int, default=128)
    args = parser.parse_args()
    if min(args.rounds, args.seconds, args.millicores, args.mib, args.normal, args.high) <= 0:
        parser.error("positive budgets, durations and rates required")
    if any(rate % (PER_SECOND * load.LANES) for rate in (args.normal, args.high)):
        parser.error("rates must divide evenly across windows and lanes")
    asyncio.run(main(args))
