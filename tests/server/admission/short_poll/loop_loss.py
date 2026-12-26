"""Replay an empty asyncio header read separately from the blocking EOF gate."""
import argparse
from dataclasses import astuple
import json
from pathlib import Path

from tests.library import busy_timeline as timeline, idle_slots
from ..busy_gap import validate
from ..driver_retirement import order
from ..drivers import event_loop
from ..repeat_selection.pairs import pairs
from ..selection_history.report import worker_path

# Python 3.12 readuntil reports no expected length. A truncated header or a
# readexactly failure while reading the body must not count as this outcome.
EMPTY = "IncompleteReadError('0 bytes read on a total of undefined expected bytes')"


def extract(root, data):
    for arm, info in data.items():
        for row in info["launches"]:
            if row["driver"] != event_loop.__name__ or row["split"] or not row["failed"]:
                continue
            folder = root / arm / row["name"]
            trace = json.loads((folder / "clients.json").read_text())
            events = sorted(timeline.events(folder / "server.log"), key=lambda e: e.ns)
            if validate.pressure(trace, events) != row["pressure"]:
                raise ValueError("different admission")
            for miss in row["misses"]:
                client = trace["clients"][miss["index"]]
                if client["failure"]["error"] != EMPTY:
                    continue
                yield dict(arm=arm, launch=row["name"], client=client,
                           events=[astuple(e) for e in events if e.port == client["port"]],
                           polls=[e.ns for e in events if e.name == "queued"])


def check(data, item):
    row, = [r for r in data[item["arm"]]["launches"] if r["name"] == item["launch"]]
    client = item["client"]
    failure = client["failure"]
    miss, = [m for m in row["misses"] if m["index"] == failure["index"]]
    n = miss["number"]
    if (row["driver"] != event_loop.__name__ or row["split"] or "prefix" in client
            or miss["error"] != "other" or miss["observation"] != "unknown"
            or failure != dict(index=miss["index"], number=n, failed=miss["failed"], error=EMPTY)
            or len(client["sends"]) != n + 1 or len(client["sent"]) != n
            or len(client["replies"]) != n or len(client["sleep"]) != n - 1):
        raise ValueError("expected an empty header read on the event loop")

    own = [timeline.Event(*e) for e in item["events"]]
    peer = timeline.connection(own, row["pressure"]["slots"])
    if peer.port != client["port"] or peer.slot != row["pressure"]["slot"]:
        raise ValueError("expected the displaced incumbent in the waiter's slot")
    worker_path(own, client, lost=True)
    (mark, poll, candidate, cas), = pairs(own, item["polls"])
    if cas.name != "retire" or row["retirements"] != 1 or row["survivors"]:
        raise ValueError("expected a single retirement")
    first = row["pressure"]["poll_ns"]
    start, end = row["server"]["start_ns"], row["server"]["end_ns"]
    accept = row["pressure"]["accept_ns"]
    if not peer.ns < first == item["polls"][0]:
        raise ValueError("wrong first positive poll")
    timeline.ordered(start, *(e.ns for e in own), end)
    timeline.ordered(first, *item["polls"], accept)
    timeline.ordered(cas.ns, timeline.one(own, "cancelled").ns)

    for i, received in enumerate(client["replies"]):
        attempt = client["sends"][i+1]
        timeline.ordered(received, attempt, client["sent"][i],
                         client["replies"][i+1] if i+1 < n else miss["failed"])
        if i:
            before, after = client["sleep"][i-1]
            timeline.ordered(received, before, before + idle_slots.BUSY_PAUSE_MS * timeline.MS,
                             after, attempt)
    last = timeline.exchange(own, client, n-1)
    follow = client["sends"][-1]
    if (follow - last["received"] != miss["pause_ns"] or
            follow - last["send"] != miss["since_send_ns"]):
        raise ValueError("wrong client interval")
    shutdown = timeline.one(own, "shutdown").ns
    timeline.ordered(last["replied"], mark.ns, poll, candidate.ns, cas.ns,
                     timeline.one(own, "read_cancel").ns, shutdown,
                     timeline.one(own, "close").ns, timeline.one(own, "release").ns, accept, end)
    timeline.ordered(shutdown, follow, miss["failed"], end)
    return dict(**last, candidate=candidate.ns, decision_ns=cas.ns, follow=follow,
                ticks=candidate.extra - mark.value, shutdown=shutdown)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("summary", type=Path)
    cli.add_argument("history", type=Path)
    args = cli.parse_args()
    data = json.loads(args.summary.read_text())
    if args.history.is_dir():
        print(json.dumps(list(extract(args.history, data)), separators=(",", ":")))
    else:
        workers = [check(data, item) for item in json.loads(args.history.read_text())]
        if not workers:
            raise ValueError("no empty header reads to check")
        print("Lean checked", order.prove(workers), "intervals")
        for w in workers:
            print(order.classify(w), w["ticks"], "ticks, ns after shutdown", w["follow"] - w["shutdown"])
