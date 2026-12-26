"""Queue the ninth client while the first eight idle intervals are fresh."""
from contextlib import ExitStack
from time import monotonic_ns, sleep

from tests.library.idle_slots import Client, LIMIT, SETTLE, SLOTS, admitted
from ...clock.replay import require


def exercise(port, silent, row):
    timing = {}
    try:
        with ExitStack() as stack:
            def incumbent():
                client = Client(port)
                stack.callback(client.close)
                if not silent:
                    fields = client.get()
                    require(fields.get("Connection", "").lower() != "close", "initial reply closed")
                return client

            first = incumbent()
            row["oldest_ns"] = monotonic_ns()
            # Head start for the oldest peer. No settling delay after filling
            # the listener: the ninth client's clock includes that wait.
            sleep(.020)
            others = [incumbent() for _ in range(SLOTS["blood"] - 1)]
            require(not any(c.closed() for c in [first, *others]), "closed before the waiter")
            seconds = admitted(port, timing)
            sleep(SETTLE)
            closed = [c.closed() for c in [first, *others]]
            row["survivors"] = closed.count(False)
            require(closed[0] and row["survivors"] == 7, "expected only the oldest peer to close")
            for client in others:
                client.get()
            require(seconds < LIMIT, "ninth client missed admission target")
    except (AssertionError, OSError, EOFError) as error:
        raise ValueError(type(error).__name__) from error
    finally:
        for key in ("start", "received"):
            if key in timing:
                row[key + "_ns"] = timing[key]
        row["end_ns"] = monotonic_ns()
