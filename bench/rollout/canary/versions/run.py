"""Move one GET route between two live example processes and back."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
from threading import Barrier

from .. import trial
from ..automatic.loss import wait_for
from .account import account

PEERS = 8
COUNT = 64  # GETs on each connection per stable phase
TIMEOUT = 5  # seconds for a client operation or arrival at the switch
TEMPLATE = Path(__file__).with_name("nginx.conf.in")


@contextmanager
def origin(app):
    port = trial.free_port()
    cmd = ["dotnet", app] if app.suffix == ".dll" else [app]
    proc = subprocess.Popen([*cmd, str(port)], stdout=subprocess.DEVNULL)
    try:
        trial.wait_ready(proc, port)
        trial.request(port, "/")
        yield port
        if proc.poll() is not None:
            raise RuntimeError(f"{app.name} exited during the rehearsal")
    finally:
        trial.stop(proc)


def stream(port, peer, switches):
    with closing(HTTPConnection(trial.HOST, port, timeout=TIMEOUT)) as client:
        client.connect()
        original = client.sock
        for seq in range(3 * COUNT + 2):
            client.request("GET", trial.PATH, headers={"X-Probe": f"{peer}-{seq}"})
            # Every peer has sent this GET and none has started reading it.
            # nginx may already have chosen a destination or even replied.
            if seq in switches:
                switches[seq].wait()
            response = client.getresponse()
            if (response.version, response.status, response.read()) != (11, 200, trial.BODY):
                raise ValueError(f"unexpected reply for {peer}-{seq}")
            if client.sock is not original:
                raise ValueError(f"lost downstream connection for {peer}-{seq}")


def exercise(nginx, old, candidate, trace, label):
    template = TEMPLATE.read_text().replace("PREVIOUS_PORT", str(old))
    with trial.edge(nginx, candidate, template=template) as (port, flag, log):
        switches = {
            COUNT: Barrier(PEERS, action=lambda: flag.touch(exist_ok=False), timeout=TIMEOUT),
            2 * COUNT + 1: Barrier(PEERS, action=flag.unlink, timeout=TIMEOUT),
        }
        with ThreadPoolExecutor(max_workers=PEERS) as pool:
            jobs = [pool.submit(stream, port, peer, switches) for peer in range(PEERS)]
            for job in jobs:
                job.result()
        expected = PEERS * (3 * COUNT + 2)
        wait_for(lambda: log.read_bytes().count(b"\n") >= expected, "missing upstream receipts")
        return account(log.read_text().splitlines(), old, candidate, PEERS, COUNT,
                       trace=trace, label=label)


def hashes(nginx, previous, candidate):
    files = {"nginx": nginx, "previous": previous, "candidate": candidate}
    for name, app in (("previous", previous), ("candidate", candidate)):
        if app.suffix == ".dll":
            files[name + "_library"] = app.with_name("Http11.dll")
    return {key: sha256(path.read_bytes()).hexdigest() for key, path in files.items()}


def run(nginx, previous, candidate, trace, label):
    before = hashes(nginx, previous, candidate)
    with origin(previous) as old, origin(candidate) as new:
        result = exercise(nginx, old, new, trace, label)
    if hashes(nginx, previous, candidate) != before:
        raise ValueError("program changed during rehearsal")
    return dict(sha256=before, per_phase=COUNT, **result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("nginx", "previous", "candidate"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--trace", type=Path, required=True, help="new file for Vigil marks")
    args = parser.parse_args()
    with args.trace.open("x") as trace:
        print(json.dumps(run(args.nginx, args.previous, args.candidate, trace, args.trace.stem)))
