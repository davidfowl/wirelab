"""Rehearse a healthy 1% window and verify the route after expiry."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from threading import Event
import time

from .. import trial
from .loss import wait_for
from .observe import observe
from .reconcile import reconcile
from .run import COUNT, main, persistent

WINDOW, INTERVAL, BUDGET = 2.5, .1, .2


def phase(port, peer, original):
    # Keep one socket across expiry. All other requests open new connections.
    start = time.perf_counter_ns()
    persistent(peer, original)
    elapsed = [time.perf_counter_ns() - start]
    elapsed.extend(trial.request(port, trial.PATH) for _ in range(COUNT - 1))
    return elapsed


def exercise(nginx, app, origin, *, edge=trial.edge):
    cancel = Event()
    with edge(nginx, origin) as (port, flag, log), ThreadPoolExecutor(max_workers=1) as pool, \
            closing(HTTPConnection(trial.HOST, port, timeout=2)) as peer:
        future = pool.submit(observe, flag.parent, origin=origin, window=WINDOW,
                             interval=INTERVAL, budget=BUDGET, cancelled=cancel.is_set)
        try:
            wait_for(lambda: flag.exists() or future.done(), "observer did not arm")
            if future.done():
                raise RuntimeError(f"observer stopped before traffic: {future.result()}")
            peer.connect()
            original = peer.sock
            during = phase(port, peer, original)
            if not flag.exists() or future.done():
                raise RuntimeError("first phase exceeded the sampling window")
            result = future.result(timeout=WINDOW + 2)
            if (flag.exists() or result["stop"] != "deadline" or result["outcome"] != "sampled"
                    or result["checks"] < 2 or not 0 < result["peak_ns"] <= BUDGET * 1e9):
                public = {key: value for key, value in result.items() if key != "snapshot"}
                raise ValueError(f"unexpected observation: {public}")
            after = phase(port, peer, original)
            if flag.exists() or app.poll() is not None:
                raise RuntimeError("sampling restarted or origin exited")
            wait_for(lambda: log.read_bytes().count(b"\n") >= 2 * COUNT, "missing log rows")
            rows = log.read_text().splitlines()
            first = trial.summarize("enabled", rows[:COUNT], during)
            last = trial.summarize("rollback", rows[COUNT:], after)
            if (result["candidate"], result["local"], result["fallback"]) != (
                    first["sampled"], COUNT - first["sampled"], 0):
                raise ValueError("observer counts differ from edge log")
            # Every client has consumed its reply and every expected log
            # record is present. No other client uses this dedicated route.
            final = reconcile(flag.parent, result, expected=2 * COUNT)
            if final["outcome"] != "sampled" or final["late"] != dict(local=COUNT, candidate=0, fallback=0):
                raise ValueError("unexpected replies after snapshot")
            del result["snapshot"]  # The temporary log is private to this run.
            return dict(result, drained=final, clients_200=len(rows), after_off=last["clients_200"],
                        after_off_selected=last["sampled"],
                        after_off_attempts=last["clients_200"] - last["upstream"]["-"])
        finally:
            cancel.set()


if __name__ == "__main__":
    main(exercise)
