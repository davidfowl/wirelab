"""Extract complete incumbent selection histories from a matched #220 capture."""
import argparse
from collections import Counter, defaultdict
from dataclasses import astuple
import json
from pathlib import Path

from tests.library import busy_timeline as timeline
from tests.server.admission.busy_gap import validate
from tests.server.admission.client_runqueue import summary

MARKERS = ("candidate", "retire", "reject", "recheck_read")


def selected_sleeps(index, peer, events, retained):
    # The compact #220 summary drops successful client pauses below
    # 100 ms. That is a different clock from the server's idle stamp.
    # Retain the missing raw sleep only for a selected wait.
    stamps = {e.value for e in events if e.name == "candidate"}
    n = 0
    for event in events:
        if event.name == "replied":
            n += 1
        if (event.name == "idle" and event.value in stamps and (index, n) not in retained
                and 2 <= n < len(peer["sends"])):
            yield [index, n, peer["replies"][n-1], peer["sends"][n],
                   peer["sleep"][n-2], peer["markers"][n-2]]


def launch(folder, row):
    trace = json.loads((folder / "clients.json").read_text())
    events = sorted(timeline.events(folder / "server.log"), key=lambda e: e.ns)
    if validate.pressure(trace, events) != row["pressure"]:
        raise ValueError("pressure does not match launch")
    waiter = trace["waiter"]
    ports = {c["port"] for c in trace["clients"]}
    if any(type(p) is not int or not 0 < p <= 65535 for p in ports | {waiter["port"]}):
        raise ValueError("invalid client port")
    groups = defaultdict(list)
    counts = dict.fromkeys(MARKERS, 0)
    polls = []
    for e in events:
        if e.name == "queued":
            if (e.slot, e.port) != (-1, 0):
                raise ValueError("unexpected poll identity")
            polls.append(e.ns)
        if e.port in ports:
            groups[e.port].append(e)
            if e.name in counts:
                counts[e.name] += 1

    peers = []
    retained = Counter()
    intervals = {(i, n) for i, n, *_ in row["retained"]}
    extra = []
    for i, peer in enumerate(trace["clients"]):
        own = groups[peer["port"]]
        if "failure" not in peer and not any(e.name in MARKERS for e in own):
            continue
        client = {k: peer[k] for k in ("port", "sends", "sent", "replies")}
        client.update((k, peer[k]) for k in ("failure", "prefix") if k in peer)
        peers.append(dict(index=i, client=client, events=[astuple(e) for e in own]))
        extra.extend(selected_sleeps(i, peer, own, intervals))
        retained.update(e.name for e in own if e.name in MARKERS)
    if retained != Counter(counts) or sum("failure" in p["client"] for p in peers) != row["failed"]:
        raise ValueError("incomplete selection or failure history")
    history = dict(name=row["name"], polls=polls, peers=peers, counts=counts, waiter=waiter)
    if extra:
        history["short"] = extra
    return history


def extract(raw, saved, output):
    records = list(summary.compact(raw))
    expected = [json.loads(line) for line in saved.read_text().splitlines()]
    if len(records) != 17 or json.loads(json.dumps(records)) != expected:
        raise ValueError("raw capture does not reproduce the 16 launch summaries")
    histories = [launch(raw / row["name"], row) for row in records[1:]]
    with output.open("x") as out:
        for history in histories:
            print(json.dumps(history, separators=(",", ":")), file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("raw", "summary", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable replay assertions")
    extract(args.raw, args.summary, args.output)
