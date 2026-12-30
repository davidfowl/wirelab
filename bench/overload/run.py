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
RATTLE = HERE.parents[1] / "src/rattle/bazel-bin/overload"
PROGRAMS = {"blood": [BLOOD], "csharp": ["dotnet", CSHARP], "rattle": [RATTLE]}
DEFAULT_SERVERS = ("blood", "csharp")


def identity(name):
    files = [PROGRAMS[name][-1]]
    if name == "csharp":
        files.append(CSHARP.with_name("Http11.dll"))
    if name == "rattle":
        binary = files[0]
        verdict = binary.with_suffix(".verdict")
        if binary.samefile(verdict):
            raise ValueError("expected a separate Rattle verdict")
        files.append(verdict)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    if name == "rattle" and len(set(hashes.values())) != 1:
        raise ValueError("native Rattle adapter differs from its verdict")
    return hashes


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
        # Never issue a burst of recovery credits when a delayed task wakes.
        # A fresh pair requires two on-time boundaries. Keep late readings for diagnosis.
        late = monotonic_ns() - due > INTERVAL // 4
        pair = fresh(previous, current, options, late)
        publication_phase = buckets[idx].phase if idx < len(buckets) else "end"
        sent = monotonic_ns()
        if publication_phase != "silent":
            await command(proc, pair)
        ack = monotonic_ns()
        rows.append(dict(phase=item.phase, counters=current, pressure=pair,
                         publication_phase=publication_phase, late=late,
                         ack_us=None if publication_phase == "silent" else (ack - sent) // 1000,
                         observed_us=(ack - initial.time_ns) // 1000))
        previous = None if late else current
    return rows


def fresh(previous, current, options, late):
    if late or previous is None or current is None or current.time_ns - previous.time_ns < INTERVAL * 3 // 4:
        return None
    return sample.normalize(previous, current, options.millicores, options.mib << 20, LIFETIME)


def recovery(rows):
    # Measure from the scheduled demand drop. Recovery needs
    # three clean windows and no subsequent misses until observation ends.
    tail = [item for item in rows if item["phase"] == "recovery"]
    first = len(rows) - len(tail)
    start_us = first * INTERVAL // 1000
    last_bad = -1
    for i, b in enumerate(tail):
        if b["successful"] != b["offered"] or b["closing_200"]:
            last_bad = i
    if len(tail) - last_bad - 1 < 3:
        return None
    end = last_bad + 4
    return max(end * INTERVAL // 1000,
               max(b["last_us"] for b in tail[:end]) - start_us) / 1000


async def trial(name, mode, options):
    artifacts = identity(name)
    proc = await asyncio.create_subprocess_exec(*PROGRAMS[name], mode,
                                                stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE)
    try:
        if await asyncio.wait_for(proc.stdout.readline(), 10) != b"ready\n":
            raise ValueError("listener failed to start")
        queue = await asyncio.to_thread(vacancy.measure, PORT)
        result = await measure(proc, options)
        proc.stdin.close()
        if await asyncio.wait_for(proc.wait(), 5) != 0 or await proc.stdout.read():
            raise ValueError("unclean server exit")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if identity(name) != artifacts:
        raise ValueError("benchmark build changed")
    return dict(server=name, mode=mode, artifacts=artifacts, queue=queue, **result)


async def measure(proc, options, *, lanes=False):
    buckets = list(schedule(options))
    initial = sample.read(proc.pid)
    jobs = [load.drive(PORT, i, initial.time_ns, buckets, INTERVAL) for i in range(load.LANES)]
    rows, *_ = await asyncio.gather(observe(proc, options, initial, buckets), *jobs)
    elapsed = monotonic_ns() - initial.time_ns
    for row, bucket in zip(rows, buckets, strict=True):
        row.update(load.summary([bucket]))
        if lanes:
            row["served"] = bucket.served
        row["last_us"] = (bucket.last_ns - initial.time_ns + 999) // 1000 if bucket.last_ns else 0
    groups = {p: load.summary([b for b in buckets if b.phase == p])
              for p in dict.fromkeys(b.phase for b in buckets)}
    return dict(elapsed_ns=elapsed,
                initial=initial, recovery_ms=recovery(rows), groups=groups, windows=rows)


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
    parser.add_argument("--servers", choices=PROGRAMS, nargs="+", default=DEFAULT_SERVERS)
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
