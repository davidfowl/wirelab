"""Delay verification relative to a one-slot listener's logged close (#173)."""
from contextlib import closing
import io
import json
import os
from time import monotonic_ns

from tests.interop import server
from tests.library import busy_timeline as timeline, idle_slots
from tests.server.admission.receive_stamps import stamps


def exchange(port, log, trace):
    with closing(idle_slots.Client(port)) as old:
        old.reader.close()
        old.reader = io.BufferedReader(stamps.StampedReader(old.peer))
        peer = old.peer.getsockname()[1]
        row = dict(port=peer, sends=[], replies=[])
        trace["clients"] = [row]

        def verify():
            old.reply()
            row["replies"].append(monotonic_ns())
            if old.reader.raw.last != trace["packet"]:
                raise ValueError("inconclusive: verification needed a later receive")

        row["sends"].append(monotonic_ns())
        old.peer.sendall(idle_slots.GET)
        timeline.until(log, peer, "replied")
        # Buffer the bytes before a waiter can trigger retirement. Even in
        # the held case a later FIN cannot supply the earlier receive stamp.
        if not old.reader.peek():
            raise ValueError("missing first reply")
        trace["packet"] = old.reader.raw.last
        if not trace["held"]:
            verify()
        with closing(idle_slots.Client(port)) as waiter:
            trace["waiter"] = dict(port=waiter.peer.getsockname()[1])
            waiter.peer.sendall(idle_slots.GET)
            timeline.until(log, peer, "close")
            if trace["held"]:
                verify()
            row["sends"].append(monotonic_ns())
            try:
                old.get()
            except AssertionError as error:
                if error.args != (b"",):
                    raise
                trace["first"] = dict(index=0, number=1, failed=monotonic_ns(), error=repr(error))
            else:
                raise AssertionError("retired connection unexpectedly answered")
            old.close()
            waiter.reply()


def capture(app, folder, held: bool):
    if not __debug__:
        raise RuntimeError("reply checks require assertions")
    folder.mkdir(parents=True)
    port = idle_slots.EXAMPLES["csharp"][1]
    log = folder / "server.log"
    trace = dict(mode="late", policy="cancel-read", controls=timeline.CONTROLS, held=held)
    with log.open("x") as output, server(["dotnet", app, str(port), "1"], port,
            env=dict(os.environ, HTTP11_BUSY_CASE="late"), stderr=output):
        trace["before"] = stamps.clock()
        try:
            exchange(port, log, trace)
        finally:
            trace["after"] = stamps.clock()
            (folder / "clients.json").write_text(json.dumps(trace) + "\n")
    timeline.inspect(trace, timeline.events(log))
