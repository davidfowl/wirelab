"""Swap an old and a current build under load, then catch two that lose replies."""
import asyncio
from pathlib import Path
import shutil
import socket
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench.rollout import run

async def lost_first_reply():
    # A closed fresh socket once looked just like a reused connection
    # stopped between requests. No handler count records this loss.
    loop = asyncio.get_running_loop()
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.setblocking(False)
        traffic = run.Traffic(listener.getsockname()[1])
        traffic.replacing = True
        task = asyncio.create_task(traffic.client(0))
        peer, _ = await loop.sock_accept(listener)
        with peer:
            await loop.sock_recv(peer, 4096)
            traffic.running = False
        await task
        if traffic.fresh_unanswered != 1 or not any("lost first reply" in msg for msg in traffic.wrong):
            raise RuntimeError("lost queued connection passed")


asyncio.run(asyncio.wait_for(lost_first_reply(), 5))
print("caught: a new connection dropped before its first reply")

# Expire the grace period as soon as the stop arrives.
CHANGES = {
    "C#": ("Server.cs", "deadline.CancelAfter(settings.ShutdownTimeout);", "deadline.Cancel();"),
    "Blood": ("shutdown.blood", "let until = deadline(grace_ms)", "let until = std.sys.Clock.now()"),
}

for name, (file, old, new) in CHANGES.items():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        commands = run.pair(name, work)
        rows, missed = asyncio.run(run.roll(name, commands, 4, lambda row: None))
        if missed:
            raise RuntimeError(f"{name}: {missed}")
        print(f"{name}: every reply arrived through {len(rows)} swaps", flush=True)
        # Keep the same current binary. The older revision needs just the
        # listener layer backported into its temporary source tree.
        old_source = run.with_listener(name, work / "archive" / run.SOURCE[name])
        held = dict(commands, o=run.build(name, work / "held", old_source))
        rows, missed = asyncio.run(run.roll(name, held, 4, lambda row: None, inherited=True))
        if missed or [row["queued_reply"] for row in rows] != list("nono"):
            raise RuntimeError(f"{name} shared listener: {missed} {rows}")
        print(f"{name}: four queued GETs crossed process gaps with no refused connections", flush=True)
        altered = work / "altered"
        shutil.copytree(ROOT / run.SOURCE[name], altered, ignore=shutil.ignore_patterns("bin", "obj"))
        source = (altered / file).read_text()
        if source.count(old) != 1:
            raise RuntimeError(f"cannot alter {name}")
        (altered / file).write_text(source.replace(old, new))
        commands["n"] = run.build(name, work / "bad", altered)
        _, missed = asyncio.run(run.roll(name, commands, 4, lambda row: None))
        if not (lost := [miss for miss in missed if " requests, clients have " in miss]):
            raise RuntimeError(f"not caught: {name}: {missed}")
        print(f"caught: {name} without a grace period: {lost[0]}", flush=True)
