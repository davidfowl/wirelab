"""Check one running origin's visible Linux cgroup v2 limits without changing them."""
import argparse
import json
from pathlib import Path

CPUS = 4
MEMORY = 512 << 20


def number(text):
    if not text.isdecimal():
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


def inspect(pid, proc=Path("/proc"), mount=Path("/sys/fs/cgroup")):
    process = proc / str(pid)
    before = identity(process, mount)
    _, group, _ = before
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

    issues = []
    if members != {pid} or children:
        issues.append("origin must be alone in a leaf group")
    if config["quota_us"] != CPUS * config["period_us"]:
        issues.append("CPU quota must equal four cores")
    if len(effective) != CPUS or allowed != effective:
        issues.append("expected four effective CPUs available to the origin")
    if config["memory_bytes"] != MEMORY:
        issues.append("memory.max must equal 512 MiB")
    if swap == "max" or number(swap) != 0:
        issues.append("swap must be disabled")
    if any(events.values()):
        issues.append("memory pressure recorded since group creation")

    # The actual hierarchy root has no cpu.max or memory.max. A namespace
    # can hide higher levels. The operator must check those on the host.
    ancestors = []
    parent = group
    while parent != mount:
        parent = parent.parent
        if parent == mount and not any((parent / f).exists() for f in ("cpu.max", "memory.max", "memory.high")):
            break
        ancestors.append(limits(parent))
    for limit in ancestors:
        if limit["quota_us"] is not None and limit["quota_us"] < CPUS * limit["period_us"]:
            issues.append("parent CPU quota below four cores")
        if limit["memory_bytes"] is not None and limit["memory_bytes"] < MEMORY:
            issues.append("parent memory limit below 512 MiB")
    if any(item["high_bytes"] is not None and item["high_bytes"] < MEMORY for item in [config, *ancestors]):
        issues.append("memory.high below 512 MiB")

    result = dict(limits=config, ancestors=ancestors, swap=swap, processes=len(members), descendants=children,
                  effective_cpus=len(effective), allowed_cpus=len(allowed), cpu=usage, events=events,
                  current_bytes=number((group / "memory.current").read_text().strip()),
                  peak_bytes=number((group / "memory.peak").read_text().strip()),
                  rss_kib=kib("VmRSS"), hwm_kib=kib("VmHWM"), issues=issues)
    if identity(process, mount) != before:
        raise ValueError("origin or group changed during sampling")
    return result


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
