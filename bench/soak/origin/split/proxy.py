"""Account for the private nginx master and both workers separately from the origin."""
import os
from pathlib import Path
from time import monotonic_ns

from bench.scale.run import processes
from .. import demand, limits
from . import receipt


def snapshot(directory, proc=Path("/proc"), mount=Path("/sys/fs/cgroup")):
    def family():
        master = limits.number((directory / "nginx.pid").read_text().strip())
        _, *workers = processes(master)  # Also handles kernels without /proc/PID/task/PID/children.
        if len(workers) != 2 or len({master, *workers}) != 3 or min(master, *workers) <= 0:
            raise ValueError("expected one nginx master and two workers")
        return [master, *sorted(workers)]

    began = monotonic_ns()
    pids = family()
    identities = {pid: limits.identity(proc / str(pid), mount) for pid in pids}
    rows = []
    for pid, (start, _, inode) in identities.items():
        process = proc / str(pid)
        # stat fields 4, 14, 15 and 22. Exclude time charged to exited children.
        fields = (process / "stat").read_text().rpartition(")")[2].split()
        if (len(fields) < 20 or limits.number(fields[19]) != start
                or pid != pids[0] and limits.number(fields[1]) != pids[0]):
            raise ValueError("different nginx process or parent")
        status = dict(line.split(":", 1) for line in (process / "status").read_text().splitlines())

        def kib(key):
            value, unit = status.get(key, "").split()
            if unit != "kB":
                raise ValueError("unexpected RSS unit")
            return limits.number(value)

        rows.append(dict(pid=pid, start_ticks=start, group_inode=inode, user_ticks=limits.number(fields[11]),
                         system_ticks=limits.number(fields[12]), rss_kib=kib("VmRSS"), hwm_kib=kib("VmHWM")))
    if family() != pids or any(limits.identity(proc / str(pid), mount) != identities[pid] for pid in pids):
        raise ValueError("nginx processes changed during sampling")
    return dict(began_ns=began, ended_ns=monotonic_ns(), hz=os.sysconf("SC_CLK_TCK"), processes=rows)


def score(plan, summary):
    """Bracket workload and recovery. Keep each lifetime high water separate."""
    cost = summary.get("proxy_cost")
    if not isinstance(cost, dict) or set(cost) != {"before", "after"}:
        raise ValueError("missing nginx measurements")
    origin = summary["origin_identity"]
    control = "control_archive" in plan and "candidate" not in plan
    before, after = cost["before"], cost["after"]
    observed = summary["recovery"]
    end = receipt.recovery_start(plan) + demand.count(
        observed, "expired_ns" if "expired_ns" in observed else "observed_ns")
    if not (plan["clock_exchange"]["stamp_ns"] <= demand.count(before, "began_ns")
            <= demand.count(before, "ended_ns")
            < plan["origin_start_ns"] - plan["uncertainty_ns"]
            < end <= demand.count(after, "began_ns") <= demand.count(after, "ended_ns")):
        raise ValueError("nginx samples do not cover traffic through recovery")
    hz = demand.count(before, "hz")
    if not hz or hz != demand.count(after, "hz"):
        raise ValueError("inconsistent nginx tick rate")

    for sample in (before, after):
        rows = sample.get("processes")
        if not isinstance(rows, list) or len(rows) != 3:
            raise ValueError("expected nginx master and two workers")
        if len({row["pid"] for row in rows} | {origin["pid"]}) != 4:
            raise ValueError("duplicate nginx or origin process")
        for row in rows:
            if not all(demand.count(row, k) for k in ("pid", "start_ticks", "group_inode", "rss_kib")):
                raise ValueError("missing nginx identity or RSS")
            if not control and row["group_inode"] == origin["group_inode"]:
                raise ValueError("nginx in origin cgroup")
            if demand.count(row, "hwm_kib") < row["rss_kib"]:
                raise ValueError("nginx RSS exceeds high water")
    ticks = 0
    peaks = []
    for first, last in zip(before["processes"], after["processes"], strict=True):
        if any(first[k] != last[k] for k in ("pid", "start_ticks", "group_inode")):
            raise ValueError("changed nginx process")
        peaks.append(max(first["hwm_kib"], last["hwm_kib"]))
        for key in ("user_ticks", "system_ticks"):
            delta = demand.count(last, key) - demand.count(first, key)
            if delta < 0:
                raise ValueError("nginx CPU counter decreased")
            ticks += delta
    return dict(cpu_ticks=ticks, hz=hz,
                rss_before_kib=sum(row["rss_kib"] for row in before["processes"]),
                rss_after_kib=sum(row["rss_kib"] for row in after["processes"]),
                hwm_kib=peaks)
