"""Compare three modes in one application using the #443 schedule and counters."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import platform
from time import monotonic_ns

from .. import run, vacancy

HERE = Path(__file__).resolve().parent
APP = HERE / "csharp/bin/Release/net11.0/Listener.dll"
MODES = ("fixed", "adaptive", "paced")
COSTS = ("cheap", "costly")


def identity():
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (APP, APP.with_name("Http11.dll"))}


async def stats(proc):
    proc.stdin.write(b"stats\n")
    await proc.stdin.drain()
    started, short, long, completed = map(int, (await asyncio.wait_for(proc.stdout.readline(), 2)).split())
    return dict(started=started, short=short, long=long, completed=completed)


async def waiter(proc, mode):
    # Separate from the measured load. Publish only when all eight POSTs already
    # own their slots. Make the GET wait for a real vacancy under high CPU.
    await run.command(proc, None)
    loop = asyncio.get_running_loop()
    published = []

    def high():
        published.append(monotonic_ns())
        asyncio.run_coroutine_threadsafe(run.command(proc, (950, 0)), loop).result(2)
        return 503 if mode == "adaptive" else 200

    before = await stats(proc)
    row = await asyncio.to_thread(vacancy.measure, run.PORT, after_grants=high)
    age = monotonic_ns() - published[0]
    after = await stats(proc)
    if age >= run.LIFETIME:
        raise ValueError("publication may have expired while the waiter was queued")
    status = 503 if mode == "adaptive" else 200
    if after["completed"] - before["completed"] != int(status == 200):
        raise ValueError("waiter dispatch disagrees with the wire")
    if after["long"] - before["long"] != int(mode == "paced"):
        raise ValueError("waiter failed to use the requested CPU policy")
    return dict(**row, status=status, age_upper_us=(age + 999) // 1000)


async def trial(mode, cost, options):
    artifacts = identity()
    proc = await asyncio.create_subprocess_exec("dotnet", APP, mode, cost,
                                                stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE)
    try:
        if await asyncio.wait_for(proc.stdout.readline(), 10) != b"ready\n":
            raise ValueError("listener failed to start")
        baseline = await asyncio.to_thread(vacancy.measure, run.PORT)
        before = await stats(proc)
        result = await run.measure(proc, options, lanes=True)
        after = await stats(proc)
        callbacks = {k: after[k] - before[k] for k in before}
        queue = await waiter(proc, mode)
        proc.stdin.close()
        if await asyncio.wait_for(proc.wait(), 5) != 0 or await proc.stdout.read():
            raise ValueError("unclean server exit")
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if identity() != artifacts:
        raise ValueError("changed build")
    return dict(server="csharp", mode=mode, cost=cost, artifacts=artifacts,
                baseline=baseline, queue=queue, callbacks=callbacks, **result)


async def main(options):
    with options.output.open("x") as out:
        for n in range(options.rounds):
            order = [(cost, mode) for cost in COSTS for mode in MODES]
            for cost, mode in (order if n % 2 == 0 else reversed(order)):
                r = await trial(mode, cost, options)
                r.update(round=n + 1, linux=platform.release(), interval_ns=run.INTERVAL,
                         millicores=options.millicores, mib=options.mib)
                out.write(json.dumps(r, separators=(",", ":")) + "\n")
                out.flush()
                b = r["groups"]["sustained"]
                print(n + 1, cost, mode, b["successful"], b["refused"], b["skipped"], b["min_lane"],
                      b["errors"], r["callbacks"], r["recovery_ms"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seconds", type=int, default=15)
    parser.set_defaults(normal=200, high=4800, millicores=200, mib=128)
    args = parser.parse_args()
    if min(args.seconds, args.rounds) < 1:
        parser.error("positive rounds and sustained seconds required")
    asyncio.run(main(args))
