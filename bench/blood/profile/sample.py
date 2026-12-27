"""Diagnostic runs only. Never use a sampled run for CPU or latency rankings."""
import os
from pathlib import Path
import signal
import subprocess
import time

from .stacks import FAMILIES, summarize

SIGNAL = signal.SIGRTMIN + 6
FREQUENCY = 500


class Sampler:
    def __init__(self, library, pprof, work, nginx):
        self.library = library.resolve(strict=True)
        self.pprof = pprof
        self.work = work
        self.nginx = nginx
        self.output = work / "cpu.0"

    def configure(self, cmd):
        # nginx clears inherited variables before the first profiler toggle.
        if self.nginx:
            config = self.work / "nginx.conf"
            config.write_text("env CPUPROFILE;\nenv CPUPROFILE_FREQUENCY;\n" + config.read_text())
        return ["env", f"LD_PRELOAD={self.library}", f"CPUPROFILE={self.work / 'cpu'}",
                f"CPUPROFILESIGNAL={SIGNAL}", f"CPUPROFILE_FREQUENCY={FREQUENCY}", *cmd]

    def start(self, pids):
        # Forked workers share the same output name. Each opens it once.
        # Rename while open before toggling the next worker. Keep the
        # client paused until every worker has its own file.
        self.fds = []
        self.outputs = []
        for pid in (pids[1:] if self.nginx else pids):
            fd = os.pidfd_open(pid)
            self.fds.append(fd)
            status = Path(f"/proc/{pid}/status").read_text().splitlines()
            caught = next(int(s.split()[1], 16) for s in status if s.startswith("SigCgt:"))
            if not caught & (1 << (SIGNAL - 1)):
                raise RuntimeError("profiler did not register switch")
            signal.pidfd_send_signal(fd, SIGNAL)
            for _ in range(200):
                if self.output.exists():
                    break
                time.sleep(.01)
            else:
                raise TimeoutError("no profile file")
            self.outputs.append(self.output.rename(self.work / f"worker{len(self.fds)}"))

    def close(self):
        for fd in getattr(self, "fds", []):
            os.close(fd)
        self.fds = []

    def stop(self):
        for fd in self.fds:
            signal.pidfd_send_signal(fd, SIGNAL)
        self.close()
        for _ in range(200):
            # gperftools appends the executable mappings when it stops.
            if all(b" r-xp " in path.read_bytes() for path in self.outputs):
                return
            time.sleep(.01)
        raise TimeoutError("unfinished profile")

    def results(self, binary):
        workers = []
        for path in self.outputs:
            raw = subprocess.check_output([self.pprof, "--collapsed", "--functions", binary, path],
                                          text=True, timeout=60)
            workers.append(summarize(raw) if raw else {})
        groups = {key: sum(w.get(key, 0) for w in workers) for key in FAMILIES}
        if not any(groups.values()):
            raise ValueError("no worker samples")
        return dict(workers=[sum(w.values()) for w in workers], frequency=FREQUENCY,
                    samples=sum(groups.values()), groups=groups)
