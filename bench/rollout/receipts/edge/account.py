"""Match one edge attempt and, for POST, one application receipt to each reply."""
from io import StringIO
import json
from pathlib import Path

from ..replay import require
from ...run import CLIENTS, PAUSE

SWAPS = 20
GRACE = 5  # seconds in the three receipt hosts
TIMEOUT = GRACE + 1  # include supervisor observation


def reconcile(lines, requests, ports):
    """Access logs are unordered. A connection ID must stay with exactly one peer."""
    pending = requests.copy()
    connections = {}
    for line in lines:
        fields = line.split()
        require(len(fields) == 8, "expected one upstream attempt")
        probe, conn, seq, method, address, upstream, status, size = fields
        require(probe in pending, "duplicate or unexpected attempt")
        peer, number, verb, generation, length = pending.pop(probe)
        require(conn.isdecimal() and connections.setdefault(peer, conn) == conn, "reconnect")
        require((seq, method) == (str(number), verb), "wrong sequence or method")
        require(address == f"127.0.0.1:{ports[generation % 2]}", "wrong origin")
        require((upstream, status, size) == ("200", "200", str(length)), "bad edge reply")
    require(not pending and len(set(connections.values())) == len(connections), "missing request or shared peer")
    return len(connections)


def replay(result, trace=None, label=""):
    """Each peer alternates GET and POST. Per-generation counts encode its route history."""
    require("failure" not in result, "failed run")
    rows = result["generations"]
    require(len(rows) == SWAPS + 1 and result["connections"] == CLIENTS + len(rows), "incomplete rollout")
    served = posts = 0
    prior = [0] * CLIENTS
    for index, row in enumerate(rows):
        require(row["version"] == "on"[index % 2] and row["drained"], "wrong version or drain")
        ready, switch, start, end = (row[k] for k in ("ready", "switch", "stop", "exit"))
        require(0 <= ready <= switch < start <= end <= start + TIMEOUT * 1_000_000, "lifecycle")
        counts, sent, done, times = (row[k] for k in ("counts", "sent", "done", "witness"))
        require(all(len(values) == CLIENTS for values in (counts, sent, done, times)), "missing peer")
        require(switch <= row["fresh"] <= start and switch < min(times) <= max(times) <= start, "reply times")
        require(start >= switch + PAUSE * 1_000_000, "short phase")
        if index:
            old = rows[index - 1]
            require(max(*times, row["fresh"]) <= old["stop"] <= old["exit"] <= start, "early retirement")
            require(old["switch"] < ready and (index == 1 or rows[index - 2]["exit"] <= ready), "overlap order")
            for sample in row["overlap"].values():
                require(all(sample[k] > 0 for k in ("rssKiB", "threads", "descriptors")), "resource reading")
            require(set(row["overlap"]) == {"retiring", "serving"}, "missing resource reading")
            if trace:
                # Observe two clients whose preceding POSTs were checked independently.
                print(f'trace "{label}replacement {index}"\n  from scenario 1 seed 0', file=trace)
                print("  observes ready, switched, witness, retired\n  expect holds\n  ready 0\n  switched 1", file=trace)
                for step, peer in enumerate(sorted((0, 1), key=times.__getitem__), 2):
                    print(f"  witness({peer + 1}) {step}", file=trace)
                print("  retired 4\n", file=trace)
        expected = []
        for peer, count in enumerate(counts):
            # At most one outstanding request can cross a switch on this connection.
            require(0 <= done[peer] <= prior[peer] <= sent[peer] <= done[peer] + 1, "stale route")
            end_seq = prior[peer] + count
            require(any(n % 2 for n in range(sent[peer], end_seq)), "no new POST")
            expected.extend(n * CLIENTS + peer + 1 for n in range(prior[peer], end_seq) if n % 2)
            prior[peer] = end_seq
        require(sorted(expected) == sorted(row["posts"]), "application receipts")
        require(row["calls"] == sum(counts) + 2, "handler calls")  # private readiness and fresh edge GET
        served += sum(counts) + 1
        posts += len(expected)
    require(served == result["attempts"], "edge total")
    return dict(replies=served, posts=posts, first_gets=result["connections"])


def recordings():
    """Render the checked records in a stable order for Vigil."""
    out = StringIO()
    for lang, name in (("dotnet", "C#"), ("blood", "Blood"), ("rattle", "Rattle")):
        result = json.loads(Path(__file__).with_name(lang + ".json").read_text())
        require(result["server"] == name, "wrong application")
        replay(result, out, label=lang + " ")
    return out.getvalue().rstrip() + "\n"


if __name__ == "__main__":
    print(recordings(), end="")
