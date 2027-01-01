"""Own a single origin's stdin until the service manager requests a drain."""
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
from time import monotonic

# The RC10 application has a two-second grace. Allow another two for
# scheduling, emitting counters and process exit. systemd owns the outer limit.
STOP_SECONDS = 4


def enter_origin(membership=Path("/proc/self/cgroup"), mount=Path("/sys/fs/cgroup")):
    """Called by the child before exec. Only manage this unit's delegated subtree."""
    path, = [line[4:] for line in membership.read_text().splitlines() if line.startswith("0::/")]
    relative = Path(path)
    if (relative.is_absolute() or ".." in relative.parts or relative.name != "wrapper"
            or not relative.parent.match("wirelab-origin@*.service")):
        raise ValueError("expected the service's delegated wrapper subgroup")
    unit = mount / relative.parent
    # Preserve the single-process leaf required by bench/soak/origin/limits.py.
    # Both siblings still count against the parent unit's CPU and memory limits.
    (unit / "cgroup.subtree_control").write_text("+cpu +cpuset +memory")
    origin = unit / "origin"
    origin.mkdir()
    for name, value in (("cpu.max", "400000 100000"), ("memory.max", str(512 << 20)),
                        ("memory.swap.max", "0"), ("cgroup.procs", str(os.getpid()))):
        (origin / name).write_text(value)
    if (origin / "cgroup.procs").read_text().split() != [str(os.getpid())]:
        raise ValueError("expected only this origin process in the new leaf")


def supervise(command, timeout=STOP_SECONDS):
    """Run once in the service's main thread. Never restart or replay a request."""
    stop_at = None

    def stop(signum, frame):
        nonlocal stop_at
        if stop_at is None:
            stop_at = monotonic() + timeout

    # A signal arriving between checking the flag and polling must wake us.
    read, write = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
    previous_fd = signal.set_wakeup_fd(write, warn_on_full_buffer=False)
    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE) as child:
            try:
                pidfd = os.pidfd_open(child.pid)
                try:
                    poller = select.poll()
                    poller.register(pidfd, select.POLLIN)
                    poller.register(read, select.POLLIN)
                    while stop_at is None and child.poll() is None:
                        for fd, _ in poller.poll():
                            if fd == read:
                                os.read(read, 4096)
                finally:
                    os.close(pidfd)
                if child.poll() is not None:
                    print(f"service: premature child exit {child.returncode}", file=sys.stderr)
                    return 1

                # #532. The frozen writer cancels ListenGracefullyAsync at
                # EOF. Sending TERM to the whole unit would bypass that path.
                child.stdin.close()
                print("service: stdin closed", file=sys.stderr)
                try:
                    status = child.wait(timeout=max(0, stop_at - monotonic()))
                except subprocess.TimeoutExpired:
                    print("service: drain timed out", file=sys.stderr)
                    return 1
                print(f"service: child exited {status}", file=sys.stderr)
                return int(status != 0 or monotonic() > stop_at)
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        signal.set_wakeup_fd(previous_fd)
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        os.close(read)
        os.close(write)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: service.py COMMAND [ARG ...]")
    command = sys.argv[1:]
    if command[0] == "--unit":
        command = [sys.executable, "-IB", __file__, "--enter", *command[1:]]
    elif command[0] == "--enter":
        enter_origin()
        os.execv(command[1], command[1:])
    sys.exit(supervise(command))
