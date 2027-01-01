"""Process observations during a C# rollout. The caller binds them to milestones."""
from pathlib import Path
from time import monotonic_ns

from bench.soak import run
from bench.soak.origin import CONNECTIONS, demand, limits, replay, resources
from bench.soak.origin.observer import rollup
from bench.soak.origin.split import queueing


def _descriptors(directory, began):
    # Like queueing.reading, retry only a descriptor that closed during this
    # walk. Count sockets and all descriptors from the same completed walk.
    retries = 0
    while True:
        try:
            links = [str(fd.readlink()) for fd in directory.iterdir()]
            return dict(fds=len(links), sockets=sum(link.startswith("socket:[") for link in links),
                        fd_retries=retries)
        except FileNotFoundError as error:
            lost = Path(error.filename or "")
            if lost.parent != directory or not lost.name.isdecimal() or monotonic_ns() - began >= replay.SECOND:
                raise
            retries += 1


def sample(group: Path, pid: int, *, rss_rollup=False, proc=Path("/proc"), mount=Path("/sys/fs/cgroup")) -> dict:
    """Observe a running origin in the caller's freshly created leaf group."""
    began = monotonic_ns()
    process = proc / str(pid)
    row = limits.inspect(pid, proc, mount)
    identity = row["identity"]
    if group.stat().st_ino != identity["group_inode"]:
        raise ValueError("origin outside the selected group")
    if rss_rollup:
        # #513. VmHWM can decrease. Retain the independent snapshot and
        # its time inside this read, before rechecking process placement.
        row["rollup"] = rollup.read(process)
    files, = [line.split() for line in (process / "limits").read_text().splitlines()
              if line.startswith("Max open files")]
    threads, = [line.split() for line in (process / "status").read_text().splitlines()
                if line.startswith("Threads:")]
    row.update(soft=int(files[3]), hard=int(files[4]), threads=int(threads[1]),
               **_descriptors(process / "fd", began))
    start, actual, inode = limits.identity(process, mount)
    if start != identity["start_ticks"] or inode != identity["group_inode"] or not actual.samefile(group):
        raise ValueError("origin or group changed during sampling")
    row.update(began_ns=began, ended_ns=monotonic_ns())
    validate([row])
    return row


def validate(samples):
    """Check one origin from idle readiness onward. No service-rate inference."""
    if not isinstance(samples, list) or not samples:
        raise ValueError("missing rollout samples")
    previous = None
    for row in samples:
        try:
            resources.validate(row, previous)
            for key in ("soft", "hard", "threads", "fds", "sockets", "fd_retries"):
                demand.count(row, key)
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError("incomplete rollout sample") from error
        if row["peak_bytes"] > resources.PEAK_BYTES or row["hwm_kib"] > run.PLAN_KIB["C#"](0):
            raise ValueError("rollout memory ceiling exceeded")
        if row["soft"] != queueing.NOFILE or row["hard"] != queueing.NOFILE:
            raise ValueError("unexpected descriptor limits")
        if not row["threads"] or not 0 < row["sockets"] <= row["fds"]:
            raise ValueError("invalid thread or socket count")
        if row["fds"] > queueing.NOFILE - queueing.RESERVE or row["sockets"] > samples[0]["sockets"] + CONNECTIONS:
            raise ValueError("rollout descriptor or socket budget exceeded")
        previous = row
