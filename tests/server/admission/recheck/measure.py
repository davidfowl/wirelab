"""Join each positive worker recheck to a verified whole GET on the same socket."""
import json
from pathlib import Path
import sys

from tests.library import busy_progress as progress, busy_timeline as timeline


def recoveries(trace, rows):
    for event in rows:
        if event.name != "recheck_read" or event.value == 0:
            continue
        index, = [i for i, c in enumerate(trace["clients"]) if c["port"] == event.port]
        own = sorted((e for e in rows if e.port == event.port), key=lambda e: e.ns)
        timeline.connection(own, progress.SLOTS)
        number = sum(e.name == "respond" and e.ns < event.ns for e in own)
        exchange = timeline.exchange(own, trace["clients"][index], number)
        # A send may begin either side of the claim. Only the successful
        # receive and the corresponding verified reply identify recovery.
        mark = max(e.ns for e in own if e.name == "idle" and e.ns <= event.ns)
        polls = [e.ns for e in rows if e.name == "queued"]
        interval = [e for e in own if mark <= e.ns <= exchange["respond"]]
        _, _, _, claim = timeline.decision(interval, polls)
        if (claim.name != "retire" or timeline.one(interval, "recheck_read") != event or
                timeline.one(interval, "read").value != event.value):
            raise ValueError("no matching claimed wait and positive read")
        timeline.ordered(claim.ns, event.ns, exchange["read"])
        timeline.ordered(exchange["send"], event.ns, exchange["received"])
        yield dict(index=index, number=number, port=event.port, slot=event.slot,
                   claim=claim.ns, recheck=event.ns, bytes=event.value, **exchange)


def report(root):
    for case, (split, logged) in progress.CASES.items():
        folder = root / case
        trace = json.loads((folder / "clients.json").read_text())
        if trace["split"] != split or trace["mode"] != "busy":
            raise ValueError("wrong workload")
        summary, misses = progress.summarize(trace)
        if logged:
            rows = list(timeline.events(folder / "server.log"))
            misses = progress.observe(trace, rows, misses)
            for miss in misses:
                if miss["observation"] == "unknown":
                    continue
                port = trace["clients"][miss["index"]]["port"]
                shutdown = timeline.one([e for e in rows if e.port == port], "shutdown")
                miss["receive_shutdown_ns"] = shutdown.ns
                timeline.ordered(miss["cancelled_ns"], shutdown.ns, miss["send_shutdown_ns"])
            summary["rechecks"] = sum(e.name == "recheck_read" for e in rows)
            if not split:
                summary["recovered"] = list(recoveries(trace, rows))
        else:
            progress.check_window(trace)
            summary["server"] = trace["metrics"]
        print(json.dumps(dict(case=case, **summary, misses=misses)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    report(Path(sys.argv[1]))
