"""Bounded process and queue check using the public multi-host budget probes."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import resource
import select
import time

from tests.library.body_budget import ADAPTERS, Peer, Servers, THREE, TWO, UPLOAD
from tests.server.admission.shared_refund.run import finish

LIMIT = 512
RSS_MIB = {"csharp": 128, "blood": 48, "rattle": 48, "rattle-compat": 48}
ONE = UPLOAD % b"Content-Length: 1"
# At the barriers the counter, queue lengths and accepted peers must agree.
STAGES = (
    ("ready", 8, [0, 0], 0),
    ("queued", 0, [1, 1], 4),
    ("joined", 2, [1, 1], 3),
    ("aborted", 1, [0, 1], 3),
    ("replaced", 0, [0, 0], 3),
    ("first done", 3, [0, 0], 2),
    ("second done", 6, [0, 0], 1),
    ("released", 8, [0, 0], 0),
    ("reuse", 8, [0, 0], 0),
)


def snapshot(pid, ports):
    root = Path("/proc") / str(pid)
    fds = list((root / "fd").iterdir())
    sockets = set()
    for fd in fds:
        try:
            target = str(fd.readlink())
        except FileNotFoundError:
            continue
        if target.startswith("socket:["):
            sockets.add(target[8:-1])
    # Linux exposes the namespace's table. Match only this child's listening inodes.
    queues = {}
    accepted = []
    for table in ("tcp", "tcp6"):
        for line in (root / "net" / table).read_text().splitlines()[1:]:
            row = line.split()
            if row[9] not in sockets:
                continue
            port = int(row[1].split(":")[1], 16)
            if row[3] == "01" and port in ports:
                accepted.append(ports.index(port))
            if row[3] == "0A":
                queues[port] = int(row[4].split(":")[1], 16)
    memory = {row.split(":")[0]: int(row.split()[1]) for row in
              (root / "status").read_text().splitlines() if row.startswith(("VmRSS:", "VmHWM:"))}
    return dict(queues=[queues[p] for p in ports[2:]], accepted=sorted(accepted),
                sockets=len(sockets), fds=len(fds),
                peak_kib=memory["VmHWM"], rss_kib=memory["VmRSS"])


# Check which listener owns each established socket, even for equal charges.
OWNERS = [[], [0, 1, 2, 3], [1, 2, 3], [1, 2, 3], [1, 2, 3], [1, 3], [1], [], []]


def validate(name, rows):
    if len(rows) != len(STAGES):
        raise ValueError("missing barrier")
    peak = 0
    recorded = any("observed_peak_kib" in row or "settling_kib" in row for row in rows)
    for row, (stage, free, queues, peers), owners in zip(rows, STAGES, OWNERS, strict=True):
        if row["accepted"] != owners or len(owners) != peers:
            raise ValueError(f"{stage} accepted peers")
        if (row["stage"], row["free"], row["queues"]) != (stage, free, queues):
            raise ValueError(f"{stage} credit or queue")
        expected = rows[0]["sockets"] + peers - int(stage not in ("ready", "queued"))
        if row["sockets"] != expected or not 0 < row["sockets"] <= row["fds"] <= LIMIT:
            raise ValueError(f"{stage} descriptor balance")
        # Raw Linux VmHWM can fall across reads (#259). Check every
        # observation, then verify the independently recorded running max.
        if recorded and "settling_kib" not in row:
            raise ValueError(f"{stage} missing settling samples")
        samples = [*row.get("settling_kib", []), (row["rss_kib"], row["peak_kib"])]
        for rss, hwm in samples:
            if not 0 < rss <= hwm <= RSS_MIB[name] * 1024:
                raise ValueError(f"{stage} RSS")
            peak = max(peak, hwm)
        # Original records used the raw high-water mark as their peak.
        # Keep their strict replay, including the three failures at join.
        stated = row.get("observed_peak_kib") if recorded else row["peak_kib"]
        if stated != peak:
            raise ValueError(f"{stage} RSS")


def schedule(servers, rows):
    a, b, c, d = servers.ports[:4]
    pid = servers.child.pid
    if resource.prlimit(pid, resource.RLIMIT_NOFILE) != (LIMIT, LIMIT):
        raise ValueError("missing descriptor limit")

    def sample(*pending):
        stage, expected, queues, peers = STAGES[len(rows)]
        limit = time.monotonic() + 2
        peak = rows[-1]["observed_peak_kib"] if rows else 0
        settling = []
        while True:
            free = servers.report("free", b)
            row = dict(stage=stage, free=free, **snapshot(pid, (a, b, c, d)))
            peak = max(peak, row["rss_kib"], row["peak_kib"])
            row.update(observed_peak_kib=peak, settling_kib=settling)
            if free > expected:
                rows.append(row)
                raise ValueError(f"{stage} premature credit {free}")
            if pending and select.select([p.socket for p in pending], [], [], 0)[0]:
                rows.append(row)
                raise ValueError(f"{stage} queued peer got data or EOF")
            # The observer's own socket can close just after its response.
            if (row["queues"] == queues and free == expected and
                    row["accepted"] == OWNERS[len(rows)] and
                    (not rows or row["sockets"] == rows[0]["sockets"] + peers - int(stage != "queued"))):
                break
            if time.monotonic() >= limit:
                rows.append(row)
                raise ValueError(f"{stage} did not settle: {row}")
            settling.append([row["rss_kib"], row["peak_kib"]])
            time.sleep(.005)
        rows.append(row)

    def refuse(request):
        with Peer(b, request) as peer:
            peer.expect("over budget", 503)
            if peer.socket.recv(1):
                raise ValueError("expected EOF after refusal")

    def complete(peer, count):
        if finish(peer, count) != 200:
            raise ValueError("missing final 200")

    with ExitStack() as stack:
        def hold(port, data):
            peer = stack.enter_context(Peer(port, data))
            peer.expect("initial grant", 100)
            return peer

        sample()
        stopping, survivor, abort, normal = [hold(p, TWO) for p in (a, b, c, d)]
        left, right = [stack.enter_context(Peer(p, THREE)) for p in (c, d)]
        sample(left, right)
        refuse(ONE)
        servers.stop()
        if stopping.socket.recv(1):
            raise ValueError("stopped request did not close")
        sample(left, right)
        refuse(THREE)
        abort.socket.close()
        left.expect("replacement C", 100)
        sample(right)
        refuse(TWO)
        complete(normal, 2)
        right.expect("replacement D", 100)
        sample()
        refuse(ONE)
        complete(left, 3)
        sample()
        complete(right, 3)
        sample()
        complete(survivor, 2)
        sample()
        complete(hold(c, THREE), 3)
        sample()


def run(name, output, compat=None):
    if name == "rattle-compat":
        command = [str(compat.resolve()), "--body-budget"]
    else:
        command = ADAPTERS[{"csharp": ".NET 11", "blood": "Blood", "rattle": "Native Rattle"}[name]]
    binary = Path(command[-2])
    if name == "rattle" and binary.with_suffix(".verdict").read_bytes() != binary.read_bytes():
        raise ValueError("native handler differs from its verdict")
    paths = [binary, binary.with_name("Http11.dll")] if name == "csharp" else [binary]
    result = dict(server=name, hashes=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths],
                  fd_limit=LIMIT, rss_limit_mib=RSS_MIB[name], samples=[], passed=False)
    with output.open("x") as stream:
        try:
            with Servers(["prlimit", f"--nofile={LIMIT}:{LIMIT}", "--", *command], 8, name != "blood") as servers:
                schedule(servers, result["samples"])
                validate(name, result["samples"])
            result["passed"] = True
        finally:
            print(json.dumps(result), file=stream)
    samples = result["samples"]
    drops = [b["stage"] for a, b in zip(samples, samples[1:]) if a["peak_kib"] > b["peak_kib"]]
    print(name, "verified", len(STAGES), "barriers. Observed peak KiB", samples[-1]["observed_peak_kib"],
          "VmHWM fell at", drops)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=RSS_MIB)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compat", type=Path)
    args = parser.parse_args()
    if (args.server == "rattle-compat") != bool(args.compat):
        parser.error("only rattle-compat requires --compat PATH")
    run(args.server, args.output, args.compat)
