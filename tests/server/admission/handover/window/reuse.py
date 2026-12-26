"""Reuse the oldest idle socket while a second client waits for a slot (#303)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from select import select
from time import monotonic_ns, sleep

from tests.library.idle_slots import Client, GET, IDLE_MS, LIMIT, SLOTS, admitted
from ..clock.control import DELAY_NS
from ..clock.queue import trace, wait_for
from ..clock.replay import ordered, require
from .waiter import idle_after_reply


def reuse(client, row):
    # No peek, retry or replacement. A successful send alone earns no reply.
    sleep(max(0, row["target_ns"] - monotonic_ns()) / 1e9)
    row["reuse_send_ns"] = monotonic_ns()
    try:
        client.peer.sendall(GET)
        row["reuse_sent_ns"] = monotonic_ns()
        headers = client.reply()
        row["reuse_reply_ns"] = monotonic_ns()
        row["announced"] = headers.get("Connection", "").lower() == "close"
        if row["announced"]:
            client.close()  # Honor the warning so finish_output need not wait for its drain timeout.
    except (AssertionError, OSError, ValueError) as error:
        row.update(reuse_error=type(error).__name__, reuse_failed_ns=monotonic_ns())


def exercise(port, log, row, *, delay_ns=DELAY_NS):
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
            oldest = answered()
            row["initial_ns"] = monotonic_ns()
            row["target_ns"] = row["initial_ns"] + delay_ns
            sleep(.01)
            others = [answered() for _ in range(SLOTS["blood"] - 2)]
            peers = [c.peer.getsockname()[1] for c in [oldest, *others]]
            if log is not None:
                idle = row["idle_ns"] = idle_after_reply(log, peers)
                require(idle[0] < min(idle[1:]), "reuse peer was not uniquely oldest")
                a = first.peer.getsockname()[1]

            ninth = connect()
            ninth.peer.sendall(GET[:len(GET) // 2])
            require(first.get().get("Connection", "").lower() == "close", "A did not announce close")
            first.close()
            if log is not None:
                nine = ninth.peer.getsockname()[1]
                workers = wait_for(log, [nine], "accept")
                require(workers[a]["slot"] == workers[nine]["slot"] and workers[a]["reply"][1] == 1,
                        "ninth client did not take A's announced slot")
                row.update(announced_ns=workers[a]["reply"][0], accepted_ns=workers[nine]["accept"][0])

            # Time the entire tenth reply independently even if the reuse fails.
            timing = {}
            with ThreadPoolExecutor(max_workers=1) as executor:
                attempt = executor.submit(reuse, oldest, row)
                try:
                    seconds = admitted(port, timing)
                    row.update(duration_ms=seconds * 1000, waiter_ok=seconds < LIMIT)
                except (AssertionError, OSError, ValueError) as error:
                    row.update(waiter_ok=False, waiter_error=type(error).__name__)
                attempt.result()
            row.update({k + "_ns": t for k, t in timing.items() if k != "port"})
            if log is not None:
                workers = trace(log)
                worker = workers[peers[0]]
                row["oldest"] = {k: v for k, v in worker.items() if k != "accept"}
                if timing.get("port") in workers:
                    tenth = workers[timing["port"]]
                    row["same_slot"] = tenth["slot"] == worker["slot"]
                    row["tenth_accept_ns"] = tenth["accept"][0]

            require("reuse_reply_ns" in row, "oldest peer lost reuse")
            require(row["announced"], "reused reply did not announce close")
            require(row["waiter_ok"], "tenth client missed admission target")
            require(row["target_ns"] <= row["reuse_send_ns"], "reuse attempted too early")
            ordered([row["initial_ns"], timing["start"], timing["sent"], row["reuse_send_ns"],
                     timing["received"]])
            require(not select([c.peer for c in [ninth, *others]], [], [], 0)[0], "another peer ended")
            if log is not None:
                require(row.get("same_slot") and worker["reply"][1] == 1 and worker["admit"][1] == 2,
                        "tenth client did not take the reused slot")
                ordered([row["reuse_send_ns"], worker["admit"][0], worker["reply"][0],
                         worker["leave"][0], row["tenth_accept_ns"], timing["received"]])
    except (AssertionError, KeyError, OSError) as error:
        raise ValueError(type(error).__name__) from error
