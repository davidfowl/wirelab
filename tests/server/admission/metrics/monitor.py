"""One Linux .NET 11 server process, sampled on either side of a workload.

CPU and managed allocations include the runtime and observer. RSS is sampled
afterwards and its high-water mark includes startup. Linux schedstat sums
runnable time denied a CPU for threads still present at the end. Exited
threads can be missed. Only named workers contribute to worker_wait_ns.
A separate marker samples the managed global queue every 25 ms with at most
one item outstanding. Its delay includes dispatch and scheduling. It cannot
attribute a particular request to a worker.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import time

HERE = Path(__file__).resolve().parent
PACKET = struct.Struct("=7q")


def build(work: Path) -> Path:
    project = work.resolve() / "meter"
    project.mkdir(parents=True)
    for source in ("StartupHook.cs", "Meter.csproj"):
        shutil.copy(HERE / source, project)
    shutil.copy(HERE.parents[3] / "global.json", project)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=300)
    return project / "bin/Release/net11.0/Meter.dll"


def _address(folder):
    # Linux abstract socket, no file to remove and no path-length constraint.
    key = folder.stat()
    return f"http11-{key.st_dev}-{key.st_ino}"


def environment(hook: Path, folder: Path) -> dict:
    folder.mkdir(exist_ok=True, parents=True)
    return dict(os.environ, DOTNET_STARTUP_HOOKS=str(hook.resolve()), HTTP11_METER=_address(folder))


def _threads(proc):
    threads = {}
    workers = set()
    for task in (proc / "task").iterdir():
        try:
            delay = int((task / "schedstat").read_text().split()[1])
            if (task / "comm").read_text().strip() == ".NET TP Worker":
                workers.add(task.name)
            threads[task.name] = delay
        except (FileNotFoundError, ProcessLookupError):
            # A worker can exit as we enumerate it.
            continue
    if not threads:
        raise RuntimeError("Linux thread scheduler counters unavailable")
    return threads, workers


def _sample(stream):
    stream.write(b"?")
    stream.flush()
    return PACKET.unpack(stream.read(PACKET.size))


@contextmanager
def measure(pid: int, folder: Path):
    """Use once inside server(...), while the original process is still alive."""
    proc = Path(f"/proc/{pid}")
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(10)
        peer.connect(f"\0{_address(folder)}-{pid}")
        with peer.makefile("rwb") as stream:
            _sample(stream)  # warm up the hook and its reply path
            workers_start = time.monotonic_ns()
            before, old_workers = _threads(proc)
            start, cpu, allocated, *_ = _sample(stream)
            result = {}
            try:
                yield result
            finally:
                end, final_cpu, final_allocated, count, longest, total, pending = _sample(stream)
                after, workers = _threads(proc)
                workers_end = time.monotonic_ns()
                memory = {line.split()[0]: int(line.split()[1]) * 1024
                          for line in (proc / "status").read_text().splitlines()
                          if line.startswith(("VmRSS:", "VmHWM:"))}
                # Some .NET builds name every managed thread "dotnet".
                # Never attribute an unnamed thread's wait to a pool worker.
                waits = {tid: value - before.get(tid, 0) for tid, value in after.items()}
                if min(end - start, final_cpu - cpu, final_allocated - allocated, *waits.values()) < 0:
                    raise ValueError("counter went backwards")
                result.update(start_ns=start, end_ns=end, cpu_ns=final_cpu - cpu,
                              allocated_bytes=final_allocated - allocated,
                              rss_bytes=memory["VmRSS:"], peak_rss_bytes=memory["VmHWM:"],
                              workers_start_ns=workers_start, workers_end_ns=workers_end,
                              process_wait_ns=sum(waits.values()), threads_lost=len(before.keys() - after.keys()),
                              workers=len(workers), workers_lost=len(old_workers - workers),
                              worker_wait_ns=sum(waits[t] for t in workers) if workers else None,
                              max_worker_wait_ns=max((waits[t] for t in workers), default=None),
                              pool_probes=count, pool_max_ns=longest if count else None,
                              pool_total_ns=total, pool_pending_ns=pending)
