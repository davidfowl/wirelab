"""Keep nginx and the origin alive when the rollout monitor disappears or stops."""
from contextlib import closing
from http.client import HTTPConnection
import os
import signal
import subprocess
import sys
import time

from .. import trial
from .run import main, persistent

AFTER = 32


def wait_for(ready, step):
    until = time.monotonic() + 3
    while not ready():
        if time.monotonic() >= until:
            raise TimeoutError(step)
        time.sleep(.001)


def check(nginx, app, origin, pause):
    # Force selection so even the first request on the original socket
    # would expose a flag left behind. Keep the origin healthy throughout.
    window = 1 if pause else 30
    with trial.edge(nginx, origin, all_requests=True) as (port, flag, log), \
            closing(HTTPConnection(trial.HOST, port, timeout=2)) as peer:
        cmd = [sys.executable, "-B", "-m", __package__ + ".watch", flag.parent,
               "--window", str(window)]
        with subprocess.Popen(cmd, stdout=subprocess.DEVNULL) as monitor:
            try:
                wait_for(flag.exists, "monitor did not arm")
                peer.connect()
                original = peer.sock
                persistent(peer, original)
                start = time.monotonic_ns()
                if pause:
                    monitor.send_signal(signal.SIGSTOP)
                    wait_for(lambda: os.waitid(os.P_PID, monitor.pid, os.WSTOPPED | os.WNOHANG),
                             "monitor did not pause")
                    if not flag.exists():
                        raise RuntimeError("lease ended before pause")
                else:
                    monitor.kill()
                    if monitor.wait(timeout=2) != -signal.SIGKILL:
                        raise RuntimeError("expected monitor loss")
                wait_for(lambda: not flag.exists(), "switch stayed on")
                delay = time.monotonic_ns() - start
                for _ in range(AFTER):
                    persistent(peer, original)
                    trial.request(port, trial.PATH)
                if pause:
                    if monitor.poll() is not None:
                        raise RuntimeError("paused monitor exited")
                    monitor.send_signal(signal.SIGCONT)
                    if monitor.wait(timeout=2) != 0 or flag.exists():
                        raise RuntimeError("unexpected resume")
                    persistent(peer, original)
                if app.poll() is not None:
                    raise RuntimeError("origin exited")
                trial.request(origin, "/")
                count = 2 * AFTER + int(pause)
                wait_for(lambda: len(log.read_text().splitlines()) >= count + 1, "missing log rows")
                rows = [r.split()[:5] for r in log.read_text().splitlines()]
                if rows != [["candidate", "1", "200", "200", "12"]] + [["local", "1", "-", "200", "12"]] * count:
                    raise ValueError("unexpected route after monitor loss")
                return dict(window_s=window, signal_to_observed_off_us=delay / 1000,
                            local_after=count, upstream_after=sum(r[2] != "-" for r in rows[1:]))
            finally:
                if monitor.poll() is None:
                    monitor.send_signal(signal.SIGCONT)
                    trial.stop(monitor)


def loss(nginx, app, origin):
    return dict(killed=check(nginx, app, origin, False), paused=check(nginx, app, origin, True))


if __name__ == "__main__":
    main(loss)
