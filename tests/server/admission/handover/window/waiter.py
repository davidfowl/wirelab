"""Repeat the #300 second-waiter schedule with and without Blood trace points."""
from contextlib import ExitStack
from select import select
from time import monotonic, monotonic_ns, sleep

from tests.library.idle_slots import Client, GET, IDLE_MS, LIMIT, SLOTS, admitted
from ..clock.queue import trace, wait_for
from ..clock.replay import ordered, require


def idle_after_reply(log, peers):
    # A worker may first go idle between accept and the first request.
    # Wait for the idle interval that starts after its persistent reply.
    until = monotonic() + 2
    while monotonic() < until:
        workers = trace(log)
        ready = [workers.get(p, {}) for p in peers]
        if all("reply" in w and "idle" in w and w["reply"][0] <= w["idle"][0] for w in ready):
            require(all(w["reply"][1] == 0 and "leave" not in w for w in ready), "lost idle peer")
            return [w["idle"][1] for w in ready]
        sleep(.001)
    raise ValueError("missing idle interval after initial reply")


def exercise(port, log, row, *, move_delay_ms=0):
    try:
        with ExitStack() as stack:
            def connect():
                client = Client(port)
                stack.callback(client.close)
                return client

            def answered():
                client = connect()
                require(client.get().get("Connection", "").lower() != "close", "premature announced close")
                return client

            first = answered()
            sleep(IDLE_MS / 1000 + .01)
            others = [answered() for _ in range(SLOTS["blood"] - 1)]
            if log is not None:
                peers = [c.peer.getsockname()[1] for c in others]
                row["idle_ns"] = idle_after_reply(log, peers)
                a = first.peer.getsockname()[1]

            # Age the idle intervals while the listener has no queued client.
            if move_delay_ms > 0:
                row.update(move_delay_ms=move_delay_ms, delay_start_ns=monotonic_ns())
                sleep(move_delay_ms / 1000)
                row["delay_end_ns"] = monotonic_ns()

            ninth = connect()
            ninth.peer.sendall(GET[:len(GET) // 2])
            require(first.get().get("Connection", "").lower() == "close", "A did not announce close")
            first.close()
            if log is not None:
                nine = ninth.peer.getsockname()[1]
                workers = wait_for(log, [nine], "accept")
                require(workers[nine]["slot"] == workers[a]["slot"], "ninth client did not take A's slot")
                require(workers[a]["reply"][1] == 1, "missing announced handover")
                row["announced_ns"] = workers[a]["reply"][0]
                row["accepted_ns"] = workers[nine]["accept"][0]
                require(all("leave" not in workers[p] for p in peers), "idle slot lost before tenth client")

            # Without probes only the client order and wire results are observable.
            require(not select([c.peer for c in others], [], [], 0)[0], "idle peer ended before tenth client")
            timing = {}
            seconds = admitted(port, timing)
            row.update(duration_ms=seconds * 1000, start_ns=timing["start"], received_ns=timing["received"])
            require(not select([ninth.peer], [], [], 0)[0], "partial request ended")
            if log is not None:
                workers = trace(log)
                require("leave" not in workers[nine], "partial request no longer occupied a slot")
                slot = workers[timing["port"]]["slot"]
                [retired] = [workers[p] for p in peers if workers[p]["slot"] == slot]
                row["retired"] = {k: retired[k] for k in ("idle", "notice", "select", "probe", "retire")}
                ordered([max(row["idle_ns"]), row["announced_ns"], row["accepted_ns"],
                         timing["start"], retired["retire"][0], timing["received"]])
            require(seconds < LIMIT, "tenth client missed admission target")
    except (AssertionError, KeyError, OSError) as error:
        raise ValueError(str(error) or type(error).__name__) from error
