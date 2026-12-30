"""Exercise the real 1% sample with a monitor independent of the client."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import time

from .. import trial
from .watch import watch

COUNT = 2000
WINDOW = 15
MAX_DOWN = 5000


def monitor(directory):
    cause = watch(directory, window=WINDOW)
    return cause, time.monotonic_ns()


class EarlyStop(RuntimeError):
    def __init__(self, origin_exit, monitor):
        self.observations = dict(origin_exit=origin_exit, monitor=monitor)
        super().__init__(f"unexpected early stop (origin_exit={origin_exit}, monitor={monitor})")


def check_before_stop(origin_exit, future):
    # Capture both observations before cleanup can change either one.
    if future.done():
        try:
            cause, _ = future.result()
        except Exception as error:
            cause = type(error).__name__
    elif origin_exit is not None:
        cause = "pending"
    else:
        return
    raise EarlyStop(origin_exit, cause)


def persistent(client, original):
    client.request("GET", trial.PATH)
    response = client.getresponse()
    if (response.version, response.status, response.read()) != (11, 200, trial.BODY):
        raise ValueError("persistent reply")
    if client.sock is not original:
        raise ValueError("client reconnected")


def account(rows, starts, stopped, observed=None):
    if not 0 < len(starts) <= MAX_DOWN or len(rows) != 2 * COUNT + len(starts):
        raise ValueError("missing observations")
    # The same peer starts the healthy and post-stop phases. Every other
    # request uses a fresh connection. The driver never overlaps requests.
    routes = []
    for line in rows:
        route, sample, upstream, status, size, _, _ = line.split()
        if status != "200" or size != str(len(trial.BODY)):
            raise ValueError("client status or size")
        routes.append((route, sample, upstream))
    local = ("local", "0", "-")
    disabled = ("local", "1", "-")
    candidate = ("candidate", "1", "200")
    fallback = ("fallback", "1", "502")
    first, during, last = routes[:COUNT], routes[COUNT:-COUNT], routes[-COUNT:]
    if set(first) != {local, candidate} or set(last) != {local, disabled}:
        raise ValueError("healthy sample or rollback")
    if fallback not in during or not set(during) <= {local, disabled, fallback}:
        raise ValueError("no masked upstream failure")
    off = stopped if observed is None else min(observed, stopped)
    for start, row in zip(starts, during, strict=True):
        if start >= off and row == fallback:
            raise ValueError("post-stop upstream attempt")
    at = during.index(fallback)
    return dict(clients_200=len(rows), healthy_attempts=first.count(candidate),
                outage_requests=len(during), fallbacks=during.count(fallback),
                first_failed_get_start_to_observed_off_us=(off - starts[at]) / 1000,
                first_failed_get_start_to_monitor_return_us=(stopped - starts[at]) / 1000,
                after_off=len(last), after_off_selected=last.count(disabled),
                after_off_attempts=sum(r[2] != "-" for r in last))


def exercise(nginx, app, origin):
    with trial.edge(nginx, origin) as (port, flag, log), ThreadPoolExecutor(max_workers=1) as pool, \
            closing(HTTPConnection(trial.HOST, port, timeout=2)) as peer:
        future = pool.submit(monitor, flag.parent)
        try:
            until = time.monotonic() + 2
            while not flag.exists() and not future.done() and time.monotonic() < until:
                time.sleep(.001)
            if not flag.exists():
                raise RuntimeError("monitor did not arm")
            peer.connect()
            original = peer.sock
            persistent(peer, original)
            for _ in range(COUNT - 1):
                trial.request(port, trial.PATH)
            check_before_stop(app.poll(), future)
            trial.stop(app)
            starts = []
            observed = None
            while not future.done() and len(starts) < MAX_DOWN:
                starts.append(time.monotonic_ns())
                trial.request(port, trial.PATH)
                # Cleanup waits for the independent helper. Continue traffic
                # through that wait and check the earlier visible cutoff too.
                if observed is None and not flag.exists():
                    observed = time.monotonic_ns()
            cause, stopped = future.result(timeout=2)
            if cause != "fallback" or flag.exists():
                raise ValueError(f"expected automatic fallback stop, got {cause}")
            persistent(peer, original)
            for _ in range(COUNT - 1):
                trial.request(port, trial.PATH)
            until = time.monotonic() + 2
            while time.monotonic() < until:
                lines = log.read_text().splitlines()
                if len(lines) >= 2 * COUNT + len(starts):
                    return account(lines, starts, stopped, observed)
                time.sleep(.001)
            raise RuntimeError("incomplete edge log")
        finally:
            if not future.done():
                flag.unlink(missing_ok=True)


def run(nginx, cmd, scenario):
    origin = trial.free_port()
    app = subprocess.Popen([*cmd, str(origin)], stdout=subprocess.DEVNULL)
    try:
        trial.wait_ready(app, origin)
        trial.request(origin, "/")
        return scenario(nginx, app, origin)
    finally:
        trial.stop(app)


def main(scenario=exercise):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("nginx", "csharp", "blood", "rattle", "verdict"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    files = dict(vars(args), library=args.csharp.with_name("Http11.dll"))
    hashes = {name: sha256(path.read_bytes()).hexdigest() for name, path in files.items()}
    if hashes["rattle"] != hashes["verdict"]:
        raise ValueError("native Rattle verdict mismatch")
    print(json.dumps(dict(sha256=hashes)), flush=True)
    for name, cmd in (("csharp", ["dotnet", args.csharp]), ("blood", [args.blood]), ("rattle", [args.rattle])):
        try:
            result = run(args.nginx, cmd, scenario)
        except Exception as error:
            details = error.observations if isinstance(error, EarlyStop) else {}
            print(json.dumps(dict(server=name, failed=type(error).__name__, **details)), flush=True)
            raise
        print(json.dumps(dict(server=name, **result)), flush=True)
    if any(sha256(path.read_bytes()).hexdigest() != hashes[name] for name, path in files.items()):
        raise ValueError("artifact changed")


if __name__ == "__main__":
    main()
