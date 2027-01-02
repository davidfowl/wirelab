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
from bench.soak.origin import CONNECTIONS, WORKERS, admission, proxied, recovery, resources, sockets
from bench.soak.origin.split import application, queueing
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


def observe(pid, record):
    # Save even a rejected reading, including its raw placement and pressure counters.
    sample = resources.reading(pid, None, None)
    record["limits"].append(sample)
    resources.validate(sample, None)
    if sample["peak_bytes"] > resources.PEAK_BYTES:
        raise ValueError("origin cgroup peak")


def validate_fds(sample, listener):
    fds = sample.get("socket_fds")
    if (not isinstance(fds, dict) or len(fds) != sample["sockets"]
            or not len(fds) <= sample["fds"] <= LIMIT - queueing.RESERVE
            or fds.get(str(listener["fd"])) != listener["inode"]
            or any(not fd.isdecimal() or str(int(fd)) != fd or int(fd) >= LIMIT
                   or type(inode) is not int or inode <= 0 for fd, inode in fds.items())):
        raise ValueError("socket identities or descriptor reserve")


def validate_group(record, waves):
    readings = record.get("limits", [])
    if len(readings) != len(waves) + 2:
        raise ValueError("missing cgroup readings")
    previous = None
    for sample in readings:
        resources.validate(sample, previous)
        identity = {k: sample["identity"][k] for k in ("pid", "start_ticks", "group_inode")}
        if identity != record.get("origin_identity"):
            raise ValueError("origin identity")
        if sample["peak_bytes"] > resources.PEAK_BYTES or not 0 < sample["hwm_kib"] <= run.PLAN_KIB["C#"](0):
            raise ValueError("origin cgroup or process peak")
        previous = sample
    listener = waves[0]["samples"][0].get("listener")
    sockets.validate(listener)
    if listener["port"] != record["origin_port"]:
        raise ValueError("origin listener port")
    queues = record.get("queues", {}).get("samples", [])
    result = queueing.score(queues, listener)
    if (result["misses"] or queues[0]["sockets"] != waves[0]["samples"][0]["sockets"]
            or readings[0]["ended_ns"] > queues[0]["began_ns"]
            or readings[-2]["ended_ns"] > queues[-1]["began_ns"]
            or queues[-1]["ended_ns"] > readings[-1]["began_ns"]):
        raise ValueError("queue budget or observation window")
    for wave in waves:
        for sample in wave["samples"]:
            if sample.get("listener") != listener:
                raise ValueError("listener changed")
            validate_fds(sample, listener)


def validate_run(row, waves, *, isolated=False):
    if row["heap_limit"] != run.HEAP_LIMIT or row["fd_limit"] != LIMIT:
        raise ValueError("missing limits")
    count = len(waves)
    queries = sum(item["queries"] for item in waves)
    baseline = waves[0]["samples"][0]["sockets"]
    for item in waves:
        validate_wave(item, baseline)
    if isolated or "limits" in row or "origin_identity" in row:
        validate_group(row, waves)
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


# The server closes its descriptor a few milliseconds after the connection
# leaves the TCP table (#4). One that stays longer is counted and fails.
CLOSING_NS = resources.SECOND


async def snapshot(pid, origin, held, before, ready=lambda: True):
    """Read until the table agrees. Then wait briefly for peers we already closed."""
    closing = None
    while True:
        identities = {}
        try:
            state = sockets.snapshot(pid, origin, socket_fds=identities)
        except FileNotFoundError:
            # A credit query can close during the descriptor walk.
            await asyncio.sleep(recovery.POLL_SECONDS)
            continue
        if state["active"] == held and not state["queued"] and not state["pending_bytes"] and ready():
            now = monotonic_ns()
            closing = now if closing is None else closing
            # Count sockets by inode. Rattle has two descriptors for each.
            if len(set(identities.values()) - before) <= held or now - closing >= CLOSING_NS:
                return identities, state
        await asyncio.sleep(recovery.POLL_SECONDS)


async def wave(pid, origin, port, row, *, offset=0):
    # Leave one content byte outstanding. Each final byte changes the checksum.
    prefix = (run.PATTERN * 2)[:SIZE - 1]
    digest = run.checksum(prefix)
    holders = [run.Peer(origin) for _ in range(COUNT)]
    root = Path("/proc") / str(pid)
    # Identify the idle server's sockets before the first credit query opens one.
    idle = {}
    sockets.snapshot(pid, origin, socket_fds=idle)
    before = set(idle.values())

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
        identities, state = await snapshot(pid, origin, held, before, lambda: prefixes_read(root, origin, held))
        row["samples"].append(dict(stage=stage, free=free, socket_fds=identities, **state,
            fds=len(list((root / "fd").iterdir())), rss_kib=memory(pid, "status", "VmRSS"),
            hwm_kib=memory(pid, "status", "VmHWM")))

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
    if "limits" in row:
        observe(pid, row)


def arguments(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--nginx", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--records", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--origin-group", type=Path, help="empty dedicated cgroup v2 leaf for the origin")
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
                    if args.origin_group and resource.getrlimit(resource.RLIMIT_NOFILE) != (LIMIT, LIMIT):
                        raise ValueError("set both descriptor limits to 512 before launch")
                    with admission.origin_server("C#", WORKERS, run.BUDGET, connections=CONNECTIONS,
                                                 group=args.origin_group, totals=row["outcomes"]) as (origin, pid):
                        if args.origin_group:
                            if resource.prlimit(pid, resource.RLIMIT_NOFILE) != (LIMIT, LIMIT):
                                raise ValueError("origin descriptor limits")
                            row.update(origin_identity=proxied.origin_identity(pid), limits=[], queues={})
                            observe(pid, row)
                        else:
                            resource.prlimit(pid, resource.RLIMIT_NOFILE, (LIMIT, LIMIT))
                        with proxied.recorded_edge(args.nginx, origin, row) as (port, _, _):
                            if args.origin_group:
                                try:
                                    with application.observe(row["origin_identity"], origin, row["queues"]):
                                        measure(pid, origin, port, row)
                                finally:
                                    observe(pid, row)
                            else:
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
