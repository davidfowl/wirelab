"""Sample the RC8 C# origin's Linux listener and per-process descriptor budget."""
from pathlib import Path
import subprocess
from time import monotonic_ns

from .. import CONNECTIONS, demand, replay, sockets

BACKLOG = 1024  # bench/soak/csharp/Program.cs overrides the library default.
NOFILE = 512
RESERVE = 64  # ServerOptions.RequireDescriptors
COUNTERS = ("ListenDrops", "ListenOverflows")


def backlog(listener):
    # For a listening socket, ss reports pending accepts and the effective
    # backlog. Match the inode too, in case the port changed owners.
    endpoint = f"127.0.0.1:{listener['port']}"
    output = subprocess.check_output(
        ["ss", "-H4lnte", f"src 127.0.0.1 and sport = :{listener['port']}"], text=True, timeout=1)
    fields = output.split()
    if (len(fields) < 6 or fields[0] != "LISTEN" or fields[3] != endpoint
            or fields.count("LISTEN") != 1 or f"ino:{listener['inode']}" not in fields):
        raise ValueError("missing or different listening socket in ss")
    return dict(ss_queued=int(fields[1]), backlog=int(fields[2]))


def reading(pid, port, proc=Path("/proc"), *, check_backlog=False):
    began = monotonic_ns()
    process = proc / str(pid)
    # ss and the sysctls below read the observer's network namespace.
    if (process / "ns/net").readlink() != (proc / "self/ns/net").readlink():
        raise ValueError("origin and observer need the same network namespace")
    # A request may finish during the fd walk. Retry the whole walk,
    # keeping the original start time so the sampling gap stays visible.
    retries = 0
    while True:
        try:
            row = sockets.snapshot(pid, port, proc)
            break
        except FileNotFoundError as error:
            # #4. Three walks can race three different closes. Only retry
            # a vanished descriptor, never a missing process or TCP table.
            lost = Path(error.filename or "")
            if (lost.parent != process / "fd" or not lost.name.isdecimal()
                    or monotonic_ns() - began >= replay.SECOND):
                raise
            retries += 1
    row["fd_retries"] = retries
    row["fds"] = len(list((process / "fd").iterdir()))
    if check_backlog:
        row.update(backlog(row["listener"]))
    endpoint = f"{sockets.LOOPBACK:08X}:{port:04X}"
    with (process / "net/tcp").open() as table:
        if table.readline().split()[1:4] != ["local_address", "rem_address", "st"]:
            raise ValueError("unexpected TCP table")
        # Half-open handshakes are separate from completed accepts.
        row["syn_recv"] = 0
        for line in table:
            fields = line.split()
            if len(fields) < 4:
                raise ValueError("incomplete TCP row")
            if fields[1] == endpoint and fields[3] == "03":
                row["syn_recv"] += 1
    names, values = [line.split()[1:] for line in (process / "net/netstat").read_text().splitlines()
                     if line.startswith("TcpExt:")]
    counters = dict(zip(names, values, strict=True))
    row.update({key: int(counters[key]) for key in COUNTERS})
    limits, = [line.split() for line in (process / "limits").read_text().splitlines()
               if line.startswith("Max open files")]
    threads, = [line for line in (process / "status").read_text().splitlines() if line.startswith("Threads:")]
    net = proc / "sys/net"
    row.update(soft=int(limits[3]), hard=int(limits[4]), threads=int(threads.split()[1]),
               somaxconn=int((net / "core/somaxconn").read_text()),
               tcp_max_syn_backlog=int((net / "ipv4/tcp_max_syn_backlog").read_text()))
    sockets.recheck(pid, row["listener"], proc)
    return dict(row, began_ns=began, ended_ns=monotonic_ns())


def score(rows, listener):
    """The caller binds the idle and recovered readings to the schedule."""
    sockets.validate(listener)
    if len(rows) < 2:
        raise ValueError("missing baseline or recovery")
    first, last = rows[0], rows[-1]
    peaks = dict.fromkeys(("queued", "fds", "sockets", "threads", "syn_recv"), 0)
    limits = ("soft", "hard", "somaxconn", "tcp_max_syn_backlog")
    gap = 0
    for i, row in enumerate(rows):
        sockets.validate(row["listener"])
        for key in (*peaks, *limits, *COUNTERS, "began_ns", "ended_ns"):
            demand.count(row, key)
        if row["listener"] != listener or any(row[k] != first[k] for k in limits):
            raise ValueError("listener or limits changed")
        if not row["threads"] or not 0 < row["sockets"] <= row["fds"] or row["ended_ns"] < row["began_ns"]:
            raise ValueError("invalid process or sampling interval")
        if i:
            previous = rows[i - 1]
            if row["began_ns"] < previous["ended_ns"] or any(row[k] < previous[k] for k in COUNTERS):
                raise ValueError("overlapping samples or reversed listen counters")
            # Cover the widest possible gap between adjacent observations.
            gap = max(gap, row["ended_ns"] - previous["began_ns"])
        for key in peaks:
            peaks[key] = max(peaks[key], row[key])
    if gap > replay.SECOND:
        raise ValueError("queue observation gap exceeded one second")
    depth = demand.count(first, "backlog")
    if demand.count(last, "backlog") != depth:
        raise ValueError("backlog changed")
    endpoint_queues = [demand.count(row, "ss_queued") for row in (first, last)]
    peaks["queued"] = max(peaks["queued"], *endpoint_queues)
    delta = {key: last[key] - first[key] for key in COUNTERS}
    failures = {
        # A zero Send-Q can also mean ss lacked the effective backlog.
        # Keep that uncertainty visible without accepting the observation.
        "unconfirmed listen limit": depth == 0,
        "listen limit": depth not in (0, BACKLOG) or first["somaxconn"] < BACKLOG,
        "listen drops or overflows": any(delta.values()),
        "accept queue": peaks["queued"] > 56 or first["queued"] or last["queued"] or any(endpoint_queues),
        "descriptor limit": first["soft"] != NOFILE or first["hard"] != NOFILE,
        "descriptor reserve": peaks["fds"] > NOFILE - RESERVE,
        "socket count": peaks["sockets"] > first["sockets"] + CONNECTIONS,
        "socket recovery": last["sockets"] != first["sockets"],
    }
    return dict(samples=len(rows), max_gap_ns=gap, peaks=peaks, increases=delta,
                limits={key: first[key] for key in (*limits, "backlog")},
                misses=[k for k, failed in failures.items() if failed])
