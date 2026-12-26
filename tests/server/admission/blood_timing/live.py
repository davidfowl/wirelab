"""Join one idle reader and two queued writers to the eight-worker Blood probe."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import time

from conformance import run
from tests.interop import port_lock
from tests.library.idle_slots import SLOTS
from tests.server.admission.rattle_timing import CASE, DELAY, DRAINS, local, one_idle

PORT = 18198
ADDRESS = ("127.0.0.1", PORT)


def pressure(trace, mode):
    """Use the failing first=0 recovery order and the original payload checks."""
    case = dict(CASE, slots=SLOTS["blood"])
    large, small = run.resources(case, ADDRESS)
    with run.pressure_queue(case, ADDRESS, large, small, DRAINS) as (live, stalled, queued, _):
        trace.update(live=[local(p) for p, _ in live], writers=[local(p) for _, p in stalled],
                     queued=[local(p) for p in queued], releases=[])
        trace["held"] = trace["live"] + [trace["writers"][1]]
        for index, (release, _) in enumerate(stalled):
            run.finish(live[0], small)
            run.hold(live[0])
            if mode == "extra":
                # The ninth owner must do real work before either writer resumes.
                ninth = run.waiting(queued, case["quietMs"] / 1000, 1)
                trace["extra"] = local(ninth)
                run.fixed(queued[ninth], small)
                return
            run.waiting(queued, case["quietMs"] / 1000, 0)
            trace["releases"].append(time.monotonic_ns())
            trace["release"] = trace["releases"][0]
            release.close()
            peer = run.waiting(queued, run.TIMEOUT, 1)
            if index == 0:
                trace.update(old=local(peer), readable=time.monotonic_ns())
            else:
                trace.update(new=local(peer), second=time.monotonic_ns())
            if mode == "delayed":
                # Leave the first response unread and the other stalled writer
                # in place until both queued sockets become readable.
                new = run.waiting([p for p in queued if p != peer], DELAY, 1)
                trace.update(new=local(new), second=time.monotonic_ns())
                run.waiting(queued, 0, 2)
                run.fixed(queued[peer], small)
                run.equal(queued[peer].read(1), b"", "first replacement EOF")
                run.fixed(queued[new], small)
                run.quick(new, queued[new], small)
                for pair in live:
                    run.finish(pair, small)
                return
            reader = queued.pop(peer)
            run.fixed(reader, small)
            run.quick(peer, reader, small)
            run.hold((peer, reader))
            live.append((peer, reader))
        for pair in live:
            run.finish(pair, small)
        for pair in live:
            run.quick(*pair, small, close=True)


def settled(path):
    """Wait for each observed accept to reach the pre-release log sample."""
    until = time.monotonic() + run.TIMEOUT
    while time.monotonic() < until:
        text = path.read_text()
        accepted = text.count(" accept ")
        if accepted and accepted == text.count(" leave "):
            return
        time.sleep(.005)
    raise TimeoutError("missing worker release")


@contextmanager
def listener(app, path, trace):
    with port_lock(PORT), path.open("xb") as log, subprocess.Popen([app, str(PORT)], stdout=log) as proc:
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError(f"listener exited with {proc.returncode}")
                try:
                    with socket.create_connection(ADDRESS, run.TIMEOUT) as peer:
                        trace["ready"] = local(peer)
                    break
                except ConnectionRefusedError:
                    time.sleep(.02)
            else:
                raise TimeoutError("listener startup")
            settled(path)
            yield
            settled(path)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def capture(folder: Path, app: Path, mode: str, control=None):
    if not __debug__ or mode not in ("idle", "early", "immediate", "delayed", "extra"):
        raise ValueError("expected a timing mode with assertions enabled")
    control = mode if control is None and mode in ("early", "extra") else control
    trace = dict(mode=mode, control=control, sha256=hashlib.sha256(app.read_bytes()).hexdigest())
    try:
        with listener(app, folder / f"{mode}.log", trace):
            if mode in ("idle", "early"):
                if SLOTS["blood"] != SLOTS["rattle"]:
                    raise ValueError("the shared one-idle schedule requires equal capacities")
                one_idle(PORT, trace)
            else:
                pressure(trace, mode)
    except BaseException as exc:
        trace["failure"] = repr(exc)
        raise
    finally:
        with (folder / f"{mode}.json").open("x") as out:
            print(json.dumps(trace), file=out)
    return trace
