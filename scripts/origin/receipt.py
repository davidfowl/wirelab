"""Read delegated systemd units at readiness and replay their limits."""
from pathlib import Path
import subprocess

from bench.soak import run
from bench.soak.origin import limits, resources
from bench.soak.origin.replay import integer

PORTS = (8100, 8101)
GENERATIONS = (*PORTS, 8102)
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


def _check(samples, ports):
    pids, groups = set(), set()
    try:
        for row, port in zip(samples, ports, strict=True):
            _validate(row, port, pids, groups)
    except (KeyError, TypeError) as error:
        raise ValueError("malformed unit snapshot") from error


def check(samples):
    _check(samples, PORTS)


def check_generations(samples):
    _check(samples, GENERATIONS)


def check_lifetimes(report):
    """After validating the schedule and units, include the second read at each milestone.

    The #535 allowance only covered two historical archives. A decrease
    in either series still rejects a new rehearsal, even by one page.
    """
    previous = [None] * len(GENERATIONS)
    peaks = [0] * len(GENERATIONS)

    def observe(index, row):
        if resources.hwm_drop(row, previous[index]):
            raise ValueError("lifetime counter decreased")
        if row["peak_bytes"] > resources.PEAK_BYTES or row["hwm_kib"] > run.PLAN_KIB["C#"](0):
            raise ValueError("rollout memory ceiling exceeded")
        previous[index] = row

    def unit(index, snapshot):
        observe(index, snapshot["origin"])
        peak = integer(snapshot["parent"]["peak_bytes"])
        if not peaks[index] <= peak <= resources.PEAK_BYTES:
            raise ValueError("service peak decreased or exceeded budget")
        peaks[index] = peak

    for i, ready in enumerate(report["units"]):
        unit(i, ready)
    for point in report["samples"]:
        for i, row in enumerate(point["readings"], point["first"]):
            observe(i, row)
            unit(i, row["service"])


def unit_path(port, control, mount):
    path = Path(control)
    if not path.is_absolute() or ".." in path.parts or path.name != f"wirelab-origin@{port}.service":
        raise ValueError("unexpected control group")
    return mount / path.relative_to("/")


def snapshot(port, *, group=None, mount=Path("/sys/fs/cgroup"), proc=Path("/proc")):
    if integer(port) not in GENERATIONS:
        raise ValueError("unexpected origin port")
    if group is None:
        path = subprocess.check_output(
            ["systemctl", "show", "--property=ControlGroup", "--value", f"wirelab-origin@{port}.service"],
            text=True, timeout=5).strip()
    else:
        path = Path("/") / Path(group).relative_to(mount)
    unit = unit_path(port, path, mount)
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
