"""Join one logical busy client across announced HTTP/1.1 closes (#341)."""
from collections import defaultdict
from dataclasses import replace
import json

from tests.library import busy_progress as busy, busy_timeline as timeline
from tests.server.admission.busy_gap import validate


def meter_config(app, work):
    # The AOT-ready sample disables startup hooks even on the JIT. Keep
    # both DLLs intact and enable just the existing process meter.
    config = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
    config["runtimeOptions"]["configProperties"]["System.StartupHookProvider.IsSupported"] = True
    target = work / "meter.runtimeconfig.json"
    target.write_text(json.dumps(config))
    return target


def requests(trace):
    """A closing reply belongs to the old port. A new connection may go unused."""
    peers = {trace["waiter"]["port"]}
    for client in trace["clients"]:
        port = client["port"]
        if port in peers:
            raise ValueError("ambiguous original port")
        peers.add(port)
        changes = client.get("reconnected", [])
        ends = client.get("announced", [])
        if ends != [n for n, _ in changes] or ends != sorted(set(ends)) or any(
                not 1 <= n <= busy.ROUNDS for n in ends):
            raise ValueError("reconnect without exactly one announced close")
        after = dict(changes)
        checked = [client["replies"][0], *client["verified"]]
        if len(checked) != busy.ROUNDS + 1:
            raise ValueError("missing verification")
        for n, (sent, verified, finished) in enumerate(zip(
                client["sends"], checked, client["replies"], strict=True)):
            timeline.ordered(sent, verified, finished)
            if n:
                timeline.ordered(sent, client["sent"][n - 1], verified)
            yield port, sent, verified, n in after
            if n in after:
                port = after[n]
                if port in peers:
                    raise ValueError("ambiguous replacement port")
                peers.add(port)


def client_counts(trace):
    closes = sum(len(c.get("announced", [])) for c in trace["clients"])
    changes = sum(len(c.get("reconnected", [])) for c in trace["clients"])
    result = dict(announced=closes, reconnects=changes)
    if "first" not in trace:
        spans = list(requests(trace))
        result["verified"] = len(spans)
        result["verify_p99_ms"] = busy.distribution([end - start for _, start, end, _ in spans])["99"]
        result["close_to_reconnect_ms"] = sum(
            c["replies"][n] - c["verified"][n - 1] for c in trace["clients"]
            for n in c.get("announced", [])) / busy.MS
    return result


def dispatch(trace, rows):
    # Only the probe's readiness connection and unused replacements can
    # lack exchanges. Reject any extra dispatch, even on an unknown port.
    expected = defaultdict(list)
    for port, start, verified, close in requests(trace):
        expected[port].append((start, verified, close))
    # Verify before opening the successor. A connect can return before
    # accept, so the post-reconnect timestamp is not a lower bound.
    earliest = {port: c["verified"][n - 1] for c in trace["clients"]
                for n, port in c.get("reconnected", [])}
    waiter = trace["waiter"]
    expected[waiter["port"]].append((waiter["connected"], waiter["received"], False))
    groups = defaultdict(list)
    for event in sorted(rows, key=lambda e: e.ns):
        if event.name in ("respond", "replied") and event.port not in expected:
            raise ValueError("unexpected responding socket")
        groups[event.port].append(event)

    total = 0
    for port, exchanges in expected.items():
        events = groups[port]
        accepted = timeline.connection(events, busy.SLOTS)
        timeline.ordered(earliest.get(port, 0), accepted.ns)
        previous = accepted.ns
        calls = [e for e in events if e.name == "respond"]
        writes = [e for e in events if e.name == "replied"]
        for (start, verified, closing), call, write in zip(exchanges, calls, writes, strict=True):
            timeline.ordered(start, call.ns, verified)
            # The client can verify bytes before the worker logs completion.
            timeline.ordered(previous, call.ns, write.ns)
            previous = write.ns
            if write.value != int(closing):
                raise ValueError("worker and client disagree on closing reply")
            total += 1
    return total


def join(trace, rows):
    # Include direct handover polls for backlog evidence only. Never
    # substitute one for a watcher poll when explaining a retirement.
    pressure = [replace(r, name="queued") if r.name == "handover" else r for r in rows]
    result = dict(pressure=validate.pressure(trace, pressure),
                  **busy.queue_delay(trace["waiter"], pressure))
    result["pressure_source"] = next(e.name for e in rows if e.ns == result["pressure"]["poll_ns"]
                                     and e.name in ("queued", "handover"))
    if "first" not in trace:
        result["dispatches"] = dispatch(trace, rows)
    return result
