"""Keep terminal claims separate from attempts in the busy progress verdict."""
import argparse
from dataclasses import astuple
import json
from pathlib import Path

from tests.library import busy_progress as progress, busy_timeline as timeline


def capture(root):
    for arm in ("stock", "short"):
        for path in sorted((root / arm).glob("*/server.log")):
            log = list(timeline.events(path))
            ports = {e.port for e in log if e.name == "retire"}
            if not ports:
                continue
            clients = json.loads(path.with_name("clients.json").read_text())["clients"]
            for index, client in enumerate(clients):
                port = client["port"]
                if port not in ports or len(client["replies"]) != progress.ROUNDS + 1:
                    continue
                own = sorted((e for e in log if e.port == port), key=lambda e: e.ns)
                if sum(e.name == "candidate" for e in own) != 1:
                    continue
                candidate = timeline.one(own, "candidate")
                if max(e.ns for e in own if e.name == "replied") > candidate.ns:
                    continue
                yield dict(arm=arm, launch=path.parent.name, index=index, port=port,
                           replies=client["replies"], events=[astuple(e) for e in own],
                           polls=sorted(e.ns for e in log if e.name == "queued"))


def check(data, item):
    row, = [r for r in data[item["arm"]]["launches"] if r["name"] == item["launch"]]
    own = [timeline.Event(*e) for e in item["events"]]
    peer = timeline.connection(own, progress.SLOTS)
    pressure = row["pressure"]
    start, end = row["server"]["start_ns"], row["server"]["end_ns"]
    polls = item["polls"]
    if (polls != sorted(set(polls)) or any(e.port != peer.port for e in own)
            or not 0 < peer.port <= 65535 or peer.ns >= pressure["poll_ns"]):
        raise ValueError("ambiguous terminal connection or poll")
    timeline.ordered(start, *(e.ns for e in own), end)
    timeline.ordered(start, *polls, end)
    waiter = pressure["accept_ns"] - round(row["start_to_accept_ms"] * timeline.MS)
    if next((p for p in polls if p >= waiter), None) != pressure["poll_ns"]:
        raise ValueError("different first poll during admission")
    # Split GETs can keep the worker busy between replies. Only the
    # initial read and the final wait are required to be idle reads.
    dispatch = min(e.ns for e in own if e.name == "respond")
    first = [e for e in own if e.ns <= dispatch]
    read = timeline.one(first, "read")
    if read.value <= 0:
        raise ValueError("missing initial input")
    timeline.ordered(peer.ns, timeline.one(first, "idle").ns, read.ns, timeline.one(first, "resume").ns)
    worker_count = len(row["survivors"]) + sum("worker" in m for m in row["misses"])
    if (peer.port != item["port"] or not 0 <= item["index"] < progress.SLOTS
            or row["retirements"] <= worker_count):
        raise ValueError("expected an unmatched incumbent")
    mark, poll, candidate, cas = timeline.decision(own, item["polls"])
    writes = sorted(e.ns for e in own if e.name == "replied")
    replies = item["replies"]
    if len(writes) != progress.ROUNDS + 1 or len(replies) != len(writes) or cas.name != "retire":
        raise ValueError("expected claim after the final reply")
    starts = sorted(e.ns for e in own if e.name == "respond")
    for i, (start, write, received) in enumerate(zip(starts, writes, replies, strict=True)):
        timeline.ordered(start, write)
        timeline.ordered(start, received)
        if i:
            timeline.ordered(writes[i-1], start)
            timeline.ordered(replies[i-1] + (progress.PAUSE if i > 1 else 0), start)
    timeline.ordered(row["server"]["start_ns"], *replies, poll)
    timeline.ordered(cas.ns, timeline.one(own, "cancelled").ns)
    timeline.ordered(writes[-1], mark.ns, poll, candidate.ns, cas.ns,
                     timeline.one(own, "read_cancel").ns, timeline.one(own, "shutdown").ns,
                     timeline.one(own, "close").ns, timeline.one(own, "release").ns,
                     row["pressure"]["accept_ns"])
    return candidate.extra - mark.value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    items = list(capture(parser.parse_args().root))
    print(json.dumps(items, separators=(",", ":")))
