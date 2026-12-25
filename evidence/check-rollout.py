"""Swap an old and a current build under load, then catch two that lose replies."""
import asyncio
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bench.rollout import run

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
