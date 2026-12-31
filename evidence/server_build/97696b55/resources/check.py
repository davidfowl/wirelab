"""Measure one mixed upload wave on the archived C# load host, on private Linux loopback."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import resource
from time import monotonic_ns

from bench.library import memory
from bench.soak import paced, run
from bench.soak.origin import CONNECTIONS, WORKERS, admission, proxied, recovery, sockets
from bench.soak.origin.trial import check_candidate
from evidence.server_build import trial
from tests.server.admission.qualification.aggregate import LIMIT

SIZE = run.LARGEST
COUNT = run.BUDGET // SIZE
STAGES = (("ready", 0), ("full", COUNT), ("refused", COUNT),
          ("reset", COUNT - 1), ("replaced", COUNT), ("recovered", 0))


def validate_wave(row, baseline):
    if row["queries"] < len(STAGES):
        raise ValueError("missing limits or observations")
    for sample, (stage, held) in zip(row["samples"], STAGES, strict=True):
        if sample["stage"] != stage or sample["free"] != run.BUDGET - held * SIZE:
            raise ValueError(f"{stage} credit")
        if (sample["active"] != held or sample["queued"] or sample["pending_bytes"]
                or sample["sockets"] != baseline + held or not 0 < sample["sockets"] <= sample["fds"] <= LIMIT):
            raise ValueError(f"{stage} connections")
        if not 0 < sample["rss_kib"] <= sample["hwm_kib"] <= run.PLAN_KIB["C#"](0):
            raise ValueError(f"{stage} memory")
    if row["refusal"] != [503] or row["finished"] != COUNT:
        raise ValueError("wrong application results")
    if not 0 < row["recovery_ns"] <= recovery.LIMIT_NS:
        raise ValueError("missing recovery")


def validate_run(row, waves):
    if row["heap_limit"] != run.HEAP_LIMIT or row["fd_limit"] != LIMIT:
        raise ValueError("missing limits")
    count = len(waves)
    queries = sum(item["queries"] for item in waves)
    baseline = waves[0]["samples"][0]["sockets"]
    for item in waves:
        validate_wave(item, baseline)
    expected = "".join(f"{n} GET /echo PASSED 127.0.0.1:{row['origin_port']} 200 200\n"
                       for n in range(1, count * 2 + 1))
    if row["attempt_log"] != expected:
        raise ValueError("wrong proxy attempts")
    totals = row["outcomes"]
    if (totals["Overloaded"] != count or totals["TransportFailed"] != count
            or totals["Completed"] != (COUNT + 2) * count + queries
            or sum(totals.values()) != totals["Completed"] + 2 * count):
        raise ValueError("wrong terminal counts")
    if not (row["drained"] and row["checked_after"]):
        raise ValueError("missing recovery")


def validate(row):
    validate_run(row, [row])


def prefixes_read(root, origin, held):
    # drain() on the client alone need not wait for a server read. Require
    # empty client send and server receive queues on every live upload.
    endpoint = f"{sockets.LOOPBACK:08X}:{origin:04X}"
    send, receive = set(), set()
    for line in (root / "net/tcp").read_text().splitlines()[1:]:
        _, local, remote, state, queues, *_ = line.split()
        if state == "01":
            tx, rx = (int(value, 16) for value in queues.split(":"))
            if local == endpoint and not rx:
                receive.add(remote)
            if remote == endpoint and not tx:
                send.add(local)
    return send == receive and len(send) == held


async def wave(pid, origin, port, row, *, offset=0):
    # Leave one content byte outstanding. Each final byte changes the checksum.
    prefix = (run.PATTERN * 2)[:SIZE - 1]
    digest = run.checksum(prefix)
    holders = [run.Peer(origin) for _ in range(COUNT)]
    root = Path("/proc") / str(pid)

    async def hold(i):
        peer = holders[i]
        chunked = i % 2
        await admission.begin(peer, b"Transfer-Encoding: chunked" if chunked else b"Content-Length: %d" % SIZE, [])
        if chunked:
            peer.writer.write(b"%x\r\n" % SIZE)
        peer.writer.write(prefix)
        await peer.writer.drain()

    async def finish(i):
        peer = holders[i]
        peer.writer.write(bytes([i]) + (b"\r\n0\r\n\r\n" if i % 2 else b""))
        await peer.writer.drain()
        status, head = await peer.head()
        wanted = b"%d %d" % (SIZE, (digest * 31 + i) & 0xffffffff)
        if (status != 200 or b"content-length: %d" % len(wanted) not in head.split(b"\r\n")
                or await peer.reader.read() != wanted):
            raise ValueError("upload checksum, length or close")
        row["finished"] += 1
        peer.close()

    async def sample():
        stage, held = STAGES[len(row["samples"])]
        expected = run.BUDGET - held * SIZE
        while True:
            free = await recovery.credit(origin)
            row["queries"] += 1
            if free > expected:
                raise ValueError(f"{stage} released credit early")
            if free == expected:
                break
            await asyncio.sleep(recovery.POLL_SECONDS)

        # Stop creating observer connections before requiring socket recovery.
        while True:
            try:
                state = sockets.snapshot(pid, origin)
            except FileNotFoundError:
                # A credit query can close during the descriptor walk.
                await asyncio.sleep(recovery.POLL_SECONDS)
                continue
            del state["listener"]
            if (state["active"] == held and not state["queued"]
                    and not state["pending_bytes"] and prefixes_read(root, origin, held)):
                row["samples"].append(dict(stage=stage, free=free, **state,
                    fds=len(list((root / "fd").iterdir())), rss_kib=memory(pid, "status", "VmRSS"),
                    hwm_kib=memory(pid, "status", "VmHWM")))
                return
            await asyncio.sleep(recovery.POLL_SECONDS)

    async def marker(n):
        peer = proxied.Peer(port)
        peer.ordinal = offset + n
        token = b"?marker=%d" % peer.ordinal
        try:
            await asyncio.wait_for(peer.get(b"/echo" + token, token), run.SLOWEST)
        finally:
            peer.close()

    extra = run.Peer(origin)
    try:
        await sample()
        await asyncio.gather(*(hold(i) for i in range(COUNT)))
        await sample()
        await extra.open()
        extra.writer.write(admission.HEAD % b"Content-Length: 1")
        await admission.finish(extra, b"", 503, row["refusal"])
        extra.close()
        await marker(1)
        await sample()
        holders[-1].close(reset=True)
        await sample()
        holders[-1] = run.Peer(origin)
        await hold(COUNT - 1)
        await sample()
        start = monotonic_ns()
        await asyncio.gather(*(finish(i) for i in range(COUNT)))
        await marker(2)
        await sample()
        row["recovery_ns"] = monotonic_ns() - start
    finally:
        extra.close()
        for peer in holders:
            peer.close()


def once(pid, origin, port, row):
    row.update(samples=[], queries=0, finished=0, refusal=[])
    asyncio.run(asyncio.wait_for(wave(pid, origin, port, row), paced.EXCHANGE_TIMEOUT))


def arguments(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--nginx", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--records", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", required=True, type=Path)
    return parser


def main(args, measure, replay):
    expected = trial.selected(args.records, args.archive, args.revision, "dotnet", "left")
    check_candidate(dict(expected, collect_outcomes=True), expected)
    os.environ["DOTNET_GCHeapHardLimit"] = hex(run.HEAP_LIMIT)
    row = dict(**expected, heap_limit=run.HEAP_LIMIT, fd_limit=LIMIT, outcomes={},
               drained=False, checked_after=False, passed=False)
    with args.output.open("x") as out:
        try:
            with trial.staged(expected, args.records, args.archive, args.nginx) as verify:
                verify()
                try:
                    with admission.origin_server("C#", WORKERS, run.BUDGET, connections=CONNECTIONS,
                                                 totals=row["outcomes"]) as (origin, pid):
                        resource.prlimit(pid, resource.RLIMIT_NOFILE, (LIMIT, LIMIT))
                        with proxied.recorded_edge(args.nginx, origin, row) as (port, _, _):
                            measure(pid, origin, port, row)
                    row["drained"] = True
                finally:
                    verify()
                    row["checked_after"] = True
            replay(row)
            row["passed"] = True
        except Exception as exc:
            row["error"] = type(exc).__name__
            raise
        finally:
            print(json.dumps(row, indent=2), file=out)


if __name__ == "__main__":
    main(arguments(__doc__).parse_args(), once, validate)
