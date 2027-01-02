"""What a benchmark trial records besides its speed, so that nobody has to measure again to explain it.

Details reads /proc just before and just after the measured requests, outside the clock. It is cheap
enough for every trial. Counts attaches perf to the server and slows it down, so only bench.scale.collect
uses it, and its speeds never enter a table.
"""
from contextlib import contextmanager
import csv
import hashlib
import io
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import time

TICKS = os.sysconf("SC_CLK_TCK")
MEMORY = ("Rss", "Pss", "Pss_Anon", "Pss_File", "Private_Dirty", "AnonHugePages")
CALLS = ("read", "readv", "recvfrom", "recvmsg", "write", "writev", "sendto", "sendmsg", "sendfile64", "sendfile",
         "epoll_wait", "epoll_pwait", "epoll_pwait2", "epoll_ctl", "poll", "ppoll", "accept4", "accept", "close",
         "shutdown", "setsockopt", "getsockopt", "futex", "sched_yield", "clock_nanosleep", "clock_gettime",
         "mmap", "munmap", "madvise", "mprotect", "brk", "ioctl", "fcntl", "dup", "openat", "fstat", "pread64")
EVENTS = ("task-clock", "context-switches", "cpu-migrations", "page-faults",
          "cycles", "instructions", "cache-misses", "branch-misses")


def text(path, missing=""):
    try:
        return Path(path).read_text(errors="replace")
    except OSError:
        return missing


def fields(words):
    return {line.split(":", 1)[0]: line.split(":", 1)[1].split()[0]
            for line in words.splitlines() if ":" in line and line.split(":", 1)[1].split()}


def process(pid):
    """One process now. Switches are per thread, so that a thread that ends cannot make a count go down."""
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    threads = {}
    for task in Path(f"/proc/{pid}/task").iterdir():
        found = fields(text(task / "status"))
        if "voluntary_ctxt_switches" in found:
            threads[task.name] = (int(found["voluntary_ctxt_switches"]), int(found["nonvoluntary_ctxt_switches"]))
    status, rollup = fields(text(f"/proc/{pid}/status")), fields(text(f"/proc/{pid}/smaps_rollup"))
    return dict(user=int(stat[11]), system=int(stat[12]), minor=int(stat[7]), major=int(stat[9]), threads=threads,
                peak_kib=int(status["VmHWM"]), files=len(os.listdir(f"/proc/{pid}/fd")),
                **{name: int(rollup[name]) for name in MEMORY if name in rollup})


def network():
    """TCP segments of this network namespace, both ways and over loopback, so the client's are in them."""
    names, values = (line.split()[1:] for line in text("/proc/net/snmp").splitlines() if line.startswith("Tcp:"))
    return {name: int(value) for name, value in zip(names, values) if name in ("InSegs", "OutSegs", "RetransSegs")}


def machine_ticks():
    user, nice, system, idle, iowait, irq, softirq, steal = map(int, text("/proc/stat").split("\n", 1)[0].split()[1:9])
    return dict(busy=user + nice + system, interrupts=irq + softirq, steal=steal, idle=idle + iowait)


def snapshot(server, client):
    return dict(at=time.monotonic_ns(), server=[process(pid) for pid in server], client=process(client),
                tcp=network(), machine=machine_ticks())


def minus(after, before):
    return {name: after[name] - before[name] for name in after}


def spent(after, before):
    shared = after["threads"].keys() & before["threads"].keys()
    started = after["threads"].keys() - shared
    switches = [sum(after["threads"][t][i] - before["threads"][t][i] for t in shared)
                + sum(after["threads"][t][i] for t in started) for i in (0, 1)]
    counted = {name: after[name] - before[name] for name in ("user", "system", "minor", "major")}
    return counted | dict(sleeps=switches[0], preempted=switches[1], threads=len(after["threads"]),
                          threads_started=len(started), threads_ended=len(before["threads"].keys() - shared))


def difference(before, after):
    server = [spent(a, b) for a, b in zip(after["server"], before["server"], strict=True)]
    total = {name: sum(row[name] for row in server) for name in server[0]}
    return dict(seconds=(after["at"] - before["at"]) / 1e9, ticks_per_second=TICKS, server=total,
                client=spent(after["client"], before["client"]), tcp=minus(after["tcp"], before["tcp"]),
                machine=minus(after["machine"], before["machine"]),
                memory={when: {name: sum(row[name] for row in found["server"] if name in row)
                               for name in (*MEMORY, "peak_kib", "files")}
                        for when, found in (("before", before), ("after", after))})


class Details:
    """Pass one to measure(). Afterwards result holds what the trial cost."""

    def __init__(self):
        self.result = {}

    @contextmanager
    def __call__(self, server, client):
        before = snapshot(server, client)
        yield
        self.result.update(difference(before, snapshot(server, client)))


def per_request(row):
    """The figures a reader compares, from one record of a trial."""
    n, server, client = row["requests"], row["details"]["server"], row["details"]["client"]
    ticks = server["user"] + server["system"]
    cpu = float(row["cpu_us_per_request"])
    return dict(
        # The process clock is exact and the ticks are coarse, so the ticks only split it.
        user_us=cpu * server["user"] / ticks if ticks else None,
        system_us=cpu * server["system"] / ticks if ticks else None,
        sleeps=server["sleeps"] / n, preempted=server["preempted"] / n, faults=server["minor"] / n,
        segments=row["details"]["tcp"]["OutSegs"] / n,
        client_us=(client["user"] + client["system"]) * 1e6 / row["details"]["ticks_per_second"] / n,
        threads=server["threads"])


def digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def said(*command):
    try:
        return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None


def machine(files=()):
    """Everything about the machine that we have had to ask for after a run."""
    system = Path("/sys/devices/system")
    return dict(
        kernel=platform.release(), libc=" ".join(platform.libc_ver()), lscpu=said("lscpu"),
        model=next((line.split(":", 1)[1].strip() for line in (said("lscpu") or "").splitlines() if line.startswith("Model name")), None),
        memory_kib=fields(text("/proc/meminfo")).get("MemTotal"), cpus_allowed=len(os.sched_getaffinity(0)),
        cgroup_cpu=text("/sys/fs/cgroup/cpu.max").strip() or None,
        clock=text(system / "clocksource/clocksource0/current_clocksource").strip(),
        governor=text(system / "cpu/cpu0/cpufreq/scaling_governor").strip() or None,
        huge_pages=text("/sys/kernel/mm/transparent_hugepage/enabled").strip(),
        mitigations={path.name: text(path).strip() for path in sorted((system / "cpu/vulnerabilities").glob("*"))},
        network={name: text(f"/proc/sys/net/{name}").strip() for name in (
            "core/somaxconn", "core/rmem_max", "core/wmem_max", "ipv4/tcp_rmem", "ipv4/tcp_wmem", "ipv4/tcp_congestion_control")},
        limits=said("sh", "-c", "ulimit -n"), arenas=os.environ.get("MALLOC_ARENA_MAX"),
        commit=said("git", "rev-parse", "HEAD"), changed=said("git", "status", "--porcelain", "--untracked-files=no", "--ignore-submodules"),
        versions={name: said(*command) for name, command in {
            "dotnet": ("dotnet", "--version"), "go": ("go", "version"), "node": ("node", "--version"),
            "rustc": ("rustc", "--version"), "gcc": ("gcc", "-dumpfullversion")}.items() if shutil.which(command[0])},
        files={str(path): digest(path) for path in files})


def perf():
    """Ubuntu's wrapper refuses to start when its package is for another kernel. The program itself works."""
    found = sorted(Path("/usr/lib").glob("linux-tools-*/perf"))
    return str(found[-1]) if found else shutil.which("perf")


class Counts:
    """Count system calls and processor events while the measured requests run."""

    def __init__(self, tool, folder=None):
        self.tool, self.folder, self.result = tool, folder, {}
        known = {path.name for path in Path("/sys/kernel/tracing/events/syscalls").glob("sys_enter_*")}
        self.events = [*EVENTS, *(f"syscalls:sys_enter_{name}" for name in CALLS if f"sys_enter_{name}" in known)]

    @contextmanager
    def __call__(self, server, client):
        where = ("-p", ",".join(map(str, server)))
        with self.attach("stat", "-x", ",", "-e", ",".join(self.events), *where) as counted:
            if self.folder:
                with self.attach("record", "-F", "997", "-g", "-e", "cpu-clock", "-o", str(self.folder / "perf.data"), *where):
                    yield
            else:
                yield
        for row in csv.reader(io.StringIO(counted[0])):
            if len(row) > 2 and row[2]:
                name = row[2].removeprefix("syscalls:sys_enter_")
                # "<not supported>" stays None. A virtual machine often hides the processor's counters.
                self.result[name] = float(row[0]) if row[0][:1].isdigit() else None

    @contextmanager
    def attach(self, *command):
        said = []
        tool = subprocess.Popen([self.tool, *command], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            time.sleep(.5)
            assert tool.poll() is None, tool.stderr.read()
            yield said
        finally:
            if tool.poll() is None:
                tool.send_signal(signal.SIGINT)
            said.append(tool.communicate(timeout=60)[1])


def areas(pid):
    """Resident memory by what the mapping is."""
    sizes, kind = {}, None
    for line in text(f"/proc/{pid}/smaps").splitlines():
        words = line.split()
        if "-" in words[0] and not words[0].endswith(":"):
            name = words[5] if len(words) > 5 else "anonymous"
            kind = Path(name).name if name.startswith("/") else name
        elif words[0] == "Pss:":
            sizes[kind] = sizes.get(kind, 0) + int(words[1])
    return dict(sorted(((k, v) for k, v in sizes.items() if v), key=lambda item: -item[1]))
