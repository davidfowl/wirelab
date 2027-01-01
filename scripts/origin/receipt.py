"""Read the two delegated systemd units at readiness and replay their limits."""
from pathlib import Path
import subprocess

from bench.soak.origin import limits
from bench.soak.origin.replay import integer

PORTS = (8100, 8101)
EVENTS = ("high", "max", "oom", "oom_kill")


def _validate(row, port, pids, groups):
    if integer(row["port"]) != port:
        raise ValueError("unexpected unit order")
    origin, parent = row["origin"], row["parent"]
    if origin["issues"] != [] or limits.issues(origin):
        raise ValueError("origin limits failed")
    config = parent["limits"]
    if (origin["ancestors"][:1] != [config]
            or integer(config["quota_us"]) != limits.CPUS * integer(config["period_us"])
            or integer(config["memory_bytes"]) != limits.MEMORY or parent["swap"] != "0"):
        raise ValueError("unit limits failed")
    for group in (origin, parent):
        if not integer(group["current_bytes"]) <= integer(group["peak_bytes"]) <= limits.MEMORY:
            raise ValueError("invalid memory reading")
    if any(integer(parent["events"][key]) for key in EVENTS):
        raise ValueError("unit memory pressure")
    identity = origin["identity"]
    for seen, values in ((pids, (identity["pid"], row["wrapper_pid"])),
                         (groups, (identity["group_inode"], row["wrapper_inode"], parent["group_inode"]))):
        for value in values:
            if not integer(value) or value in seen:
                raise ValueError("missing or reused process or group")
            seen.add(value)


def check(samples):
    pids, groups = set(), set()
    try:
        for row, port in zip(samples, PORTS, strict=True):
            _validate(row, port, pids, groups)
    except (KeyError, TypeError) as error:
        raise ValueError("malformed unit snapshot") from error


def snapshot(port, *, mount=Path("/sys/fs/cgroup"), proc=Path("/proc")):
    if integer(port) not in PORTS:
        raise ValueError("unexpected origin port")
    name = f"wirelab-origin@{port}.service"
    path = Path(subprocess.check_output(
        ["systemctl", "show", "--property=ControlGroup", "--value", name], text=True, timeout=5).strip())
    if not path.is_absolute() or ".." in path.parts or path.name != name:
        raise ValueError("unexpected control group")
    unit = mount / path.relative_to("/")
    leaf, wrapper = unit / "origin", unit / "wrapper"

    def sole(group):
        pid, = (group / "cgroup.procs").read_text().split()
        return limits.number(pid)

    pid, owner = sole(leaf), sole(wrapper)
    origin = limits.inspect(pid, proc=proc, mount=mount)
    if origin["identity"]["group_inode"] != leaf.stat().st_ino:
        raise ValueError("origin changed groups")
    parent = dict(group_inode=unit.stat().st_ino, limits=limits.limits(unit),
                  swap=(unit / "memory.swap.max").read_text().strip(),
                  current_bytes=limits.number((unit / "memory.current").read_text().strip()),
                  peak_bytes=limits.number((unit / "memory.peak").read_text().strip()),
                  events=limits.counters(unit / "memory.events", EVENTS))
    row = dict(port=port, origin=origin, wrapper_pid=owner, wrapper_inode=wrapper.stat().st_ino,
               parent=parent)
    if (pid, owner) != (sole(leaf), sole(wrapper)):
        raise ValueError("unit membership changed")
    _validate(row, port, set(), set())
    return row
