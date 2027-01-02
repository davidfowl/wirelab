"""Check one running origin's visible Linux cgroup v2 limits without changing them."""
import argparse
import json
from pathlib import Path

from .observer import rollup
from .replay import integer

CPUS = 4
MEMORY = 512 << 20


def number(text):
    if not isinstance(text, str) or not text.isdecimal():
        raise ValueError("expected a nonnegative counter")
    return int(text)


def counters(path, names):
    fields = dict(line.split() for line in path.read_text().splitlines())
    if not fields.keys() >= set(names):
        raise ValueError("missing counter")
    return {key: number(fields[key]) for key in names}


def cpus(text):
    # The kernel emits disjoint ranges such as 0-1,4,7.
    result = set()
    for part in text.split(","):
        start, separator, end = part.partition("-")
        first = number(start)
        last = number(end) if separator else first
        if last < first:
            raise ValueError("reversed CPU range")
        result.update(range(first, last + 1))
    return result


def identity(process, mount):
    # Field 22 follows the parenthesized command, which can contain spaces and ')'.
    _, closing, rest = (process / "stat").read_text().rpartition(")")
    fields = rest.split()
    if not closing or len(fields) < 20:
        raise ValueError("missing process start time")
    start = number(fields[19])
    entries = [line[3:] for line in (process / "cgroup").read_text().splitlines()
               if line.startswith("0::/")]
    if len(entries) != 1 or ".." in Path(entries[0]).parts:
        raise ValueError("expected one visible cgroup v2 path")
    group = mount / entries[0].lstrip("/")
    return start, group, group.stat().st_ino


def limits(group):
    quota, period = (group / "cpu.max").read_text().split()
    if not number(period):
        raise ValueError("invalid CPU period")

    def ceiling(value):
        return None if value == "max" else number(value)

    return dict(quota_us=ceiling(quota), period_us=int(period),
                memory_bytes=ceiling((group / "memory.max").read_text().strip()),
                high_bytes=ceiling((group / "memory.high").read_text().strip()))


def inspect(pid, proc=Path("/proc"), mount=Path("/sys/fs/cgroup"), *, rss_rollup=False):
    process = proc / str(pid)
    before = identity(process, mount)
    start, group, inode = before
    status = dict(line.split(":", 1) for line in (process / "status").read_text().splitlines())
    if not status.keys() >= {"Cpus_allowed_list", "VmRSS", "VmHWM"}:
        raise ValueError("incomplete process status")
    effective = cpus((group / "cpuset.cpus.effective").read_text().strip())
    allowed = cpus(status["Cpus_allowed_list"].strip())
    members = {number(n) for n in (group / "cgroup.procs").read_text().split()}
    children = counters(group / "cgroup.stat", ["nr_descendants"])["nr_descendants"]
    config = limits(group)
    swap = (group / "memory.swap.max").read_text().strip()
    events = counters(group / "memory.events", ["high", "max", "oom", "oom_kill"])
    usage = counters(group / "cpu.stat", ["usage_usec", "nr_throttled", "throttled_usec"])

    def kib(key):
        value, unit = status[key].split()
        if unit != "kB":
            raise ValueError("unexpected RSS unit")
        return number(value)

    # The actual hierarchy root has no cpu.max or memory.max. A namespace
    # can hide higher levels. The operator must check those on the host.
    ancestors = []
    parent = group
    while parent != mount:
        parent = parent.parent
        if parent == mount and not any((parent / f).exists() for f in ("cpu.max", "memory.max", "memory.high")):
            break
        ancestors.append(limits(parent))

    # Keep process and placement identity across samples without recording host paths.
    origin = dict(pid=pid, start_ticks=start, group_inode=inode, effective=sorted(effective), allowed=sorted(allowed))
    result = dict(identity=origin, member=pid in members, processes=len(members), descendants=children,
                  limits=config, ancestors=ancestors, swap=swap,
                  effective_cpus=len(effective), allowed_cpus=len(allowed), cpu=usage, events=events,
                  current_bytes=number((group / "memory.current").read_text().strip()),
                  peak_bytes=number((group / "memory.peak").read_text().strip()),
                  rss_kib=kib("VmRSS"), hwm_kib=kib("VmHWM"))
    if rss_rollup:
        result["rollup"] = rollup.read(process)
    if identity(process, mount) != before:
        raise ValueError("origin or group changed during sampling")
    result["issues"] = issues(result)
    return result


def issues(row):
    """Recompute the observed host limits even when replaying a saved snapshot."""
    origin = row["identity"]
    if not integer(origin["pid"]) or not integer(origin["group_inode"]):
        raise ValueError("invalid process or group identity")
    integer(origin["start_ticks"])
    for name in ("effective", "allowed"):
        ids = origin[name]
        if ids != sorted({integer(cpu) for cpu in ids}) or len(ids) != integer(row[name + "_cpus"]):
            raise ValueError("inconsistent CPU list")

    problems = []
    if integer(row["processes"]) != 1 or integer(row["descendants"]) or row["member"] is not True:
        problems.append("origin must be alone in a leaf group")
    if len(origin["effective"]) != CPUS or origin["allowed"] != origin["effective"]:
        problems.append("expected four effective CPUs available to the origin")
    swap = row["swap"]
    if swap == "max" or number(swap) != 0:
        problems.append("swap must be disabled")
    events = [integer(row["events"][key]) for key in ("high", "max", "oom", "oom_kill")]
    if any(events):
        problems.append("memory pressure recorded since group creation")

    config, ancestors = row["limits"], row["ancestors"]
    if not isinstance(ancestors, list):
        raise ValueError("invalid cgroup hierarchy")
    for item in [config, *ancestors]:
        if not integer(item["period_us"]):
            raise ValueError("invalid CPU period")
        for key in ("quota_us", "memory_bytes", "high_bytes"):
            if item[key] is not None:
                integer(item[key])
    if config["quota_us"] != CPUS * config["period_us"]:
        problems.append("CPU quota must equal four cores")
    if config["memory_bytes"] != MEMORY:
        problems.append("memory.max must equal 512 MiB")
    for limit in ancestors:
        if limit["quota_us"] is not None and limit["quota_us"] < CPUS * limit["period_us"]:
            problems.append("parent CPU quota below four cores")
        if limit["memory_bytes"] is not None and limit["memory_bytes"] < MEMORY:
            problems.append("parent memory limit below 512 MiB")
    if any(item["high_bytes"] is not None and item["high_bytes"] < MEMORY for item in [config, *ancestors]):
        problems.append("memory.high below 512 MiB")
    return problems


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int, help="PID of the running origin in this namespace")
    args = parser.parse_args()
    try:
        snapshot = inspect(args.pid)
    except (OSError, ValueError) as error:
        print(json.dumps({"incomplete": type(error).__name__}))
        raise SystemExit(2)
    print(json.dumps(snapshot, indent=2))
    raise SystemExit(int(bool(snapshot["issues"])))
