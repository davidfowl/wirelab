"""Direct loopback smoke test of the RSS reader on the archived .NET applications."""
import argparse
import asyncio
from importlib import import_module
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import origin, run
from bench.soak.origin import admission, limits
from evidence.server_build import edge
from . import rollup, snapshot

rollout = import_module("evidence.server_build.b9923a21.rollout.run")
LANES = 20
BATCHES = 10
TRIPLES = 10


def sample(pid):
    process = Path("/proc") / str(pid)
    mount = Path("/sys/fs/cgroup")
    began = monotonic_ns()
    identity = limits.identity(process, mount)
    status = (process / "status").read_text()
    reading = rollup.read(process)
    if limits.identity(process, mount) != identity:
        raise ValueError("origin changed during read")
    return dict(began_ns=began, ended_ns=monotonic_ns(), rss_kib=snapshot.kib(status, "VmRSS"),
                hwm_kib=snapshot.kib(status, "VmHWM"), rollup=reading)


async def exercise(port, pid):
    peers = [run.Peer(port) for _ in range(LANES)]

    refused = dict(chunked=0, fixed=0)

    async def batch(peer):
        for i in range(TRIPLES):
            await peer.get(b"/echo?ok", b"?ok")
            await peer.get(b"/bytes/16385", run.PATTERN[:16385])
            chunked = bool(i % 2)
            try:
                await peer.upload(*run.UPLOADS[2], chunked)
            except run.Refused:
                # A 503 before Continue ends this offer. Do not retry the POST.
                refused["chunked" if chunked else "fixed"] += 1

    rows = [sample(pid)]
    try:
        for _ in range(BATCHES):
            async with asyncio.TaskGroup() as tasks:
                for peer in peers:
                    tasks.create_task(batch(peer))
            rows.append(sample(pid))
    finally:
        for peer in peers:
            peer.close()
    total = LANES * BATCHES * TRIPLES * 3
    return rows, dict(offered=total, checked=total - sum(refused.values()), refused=refused)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="original ZIPs named 18321566346.zip and 18345561612.zip")
    folder = parser.parse_args().folder
    old, writer = rollout.targets(rollout.RC9)
    report = dict(samples=[], traffic=[])
    for index, target in enumerate((old, writer, old)):
        archive = folder / ("18345561612.zip" if index == 1 else "18321566346.zip")
        with TemporaryDirectory() as tmp:
            command, verify = edge.stage(Path(tmp), archive, target)
            verify()
            with patch.dict(run.SERVERS, {"C#": command}), \
                    admission.origin_process("C#", run.WORKERS, run.BUDGET, connections=origin.CONNECTIONS) as (port, child):
                rows, traffic = asyncio.run(asyncio.wait_for(exercise(port, child.pid), timeout=60))
            verify()
            report["traffic"].append(traffic)
            report["samples"].extend(dict(first=index, readings=[row]) for row in rows)
    report["summary"] = rollup.summarize(report)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
