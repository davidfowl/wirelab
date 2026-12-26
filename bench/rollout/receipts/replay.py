"""Match a synthetic POST to one process and one reply, without inferring retry safety."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from .record import LIMIT


def require(condition, why):
    if not condition:
        raise ValueError(why)


def positive(n):
    return type(n) is int and n > 0


def read(path):
    data = {k: [] for k in ("connections", "attempts", "processes", "rows")}
    with path.open() as stream:
        for line in stream:
            key, *values = json.loads(line)
            if key in ("connections", "attempts", "processes", "rows"):
                index, record = values
                require(positive(index) and index == len(data[key]) + 1, "missing or repeated row")
                data[key].append(record)
            else:
                require(key not in data and len(values) == 1, "repeated header")
                data[key] = values[0]
    return data


def classify(data):
    """Return one category per attempt, including a recorded but unanswered effect."""
    attempts, connections, processes = (data[k] for k in ("attempts", "connections", "processes"))
    require(processes and positive(data["clients"]), "missing processes or clients")
    require(0 < len(attempts) <= LIMIT, "unexpected attempt count")
    effects = {}
    last = 0
    for index, proc in enumerate(processes):
        require(proc["who"] == "on"[index % 2], "unexpected version")
        times = [proc[k] for k in ("start", "stop", "end")]
        require(all(map(positive, times)) and last <= times[0] <= times[1] <= times[2], "process order")
        last = times[-1]
        require(isinstance(proc["posts"], list), "missing application report")
        for number in proc["posts"]:
            require(positive(number) and number <= len(attempts), "unknown POST")
            require(number not in effects, "duplicate application effect")
            effects[number] = index

    # Version names alternate. A request may wait on the inherited descriptor
    # before a process exists. Require one possible owner for its first reply.
    owners = {}
    for number, (client, opened, first, label) in enumerate(connections, 1):
        require(type(client) is int and 0 <= client < data["clients"], "invalid client")
        require(positive(opened) and opened <= last, "invalid open time")
        if first is None and label is None:
            # A failed first exchange is a rollout miss in its own right.
            # A separate POST on that socket cannot borrow another's owner.
            continue
        require(positive(first) and opened <= first <= last, "first reply missing")
        possible = [i for i, proc in enumerate(processes)
                    if proc["who"] == label and proc["start"] <= first and opened <= proc["end"]]
        require(len(possible) == 1, "uncertain connection owner")
        owners[number] = possible[0]

    previous, results, closed = {}, [], set()
    prior_send = 0
    for number, (conn, send, end, reply) in enumerate(attempts, 1):
        require(positive(conn) and conn <= len(connections), "unknown connection")
        require(conn not in closed, "POST after lost reply")
        client, opened, first, label = connections[conn - 1]
        require(positive(send) and positive(end) and max(opened, prior_send, previous.get(client, 0))
                <= send <= end <= last, "invalid attempt order")
        prior_send, previous[client] = send, end
        if reply is None:
            closed.add(conn)
        effect = effects.get(number)
        if first is None:
            require(reply is None, "reply on unanswered connection")
            if effect is None:
                results.append("fresh without reply")
            else:
                proc = processes[effect]
                require(proc["start"] <= end and send <= proc["end"], "effect outside process lifetime")
                results.append("effect without reply")
            continue
        index = owners[conn]
        owner = processes[index]
        if send < first:
            require(first <= end and reply == label, "first POST missing a reply")
        if effect is not None:
            require(effect == index and owner["start"] <= end and send <= owner["end"],
                    "wrong process for application effect")
        if reply is not None:
            require(reply == label and effect is not None, "reply without matching effect")
            results.append("answered")
        elif effect is not None:
            results.append("effect without reply")
        else:
            # Bounds on the supervisor clock. Stop precedes closing stdin.
            # The app may already be gone when its report is observed.
            if send < owner["stop"]:
                results.append("before stop")
            elif send <= owner["end"]:
                results.append("during stop")
            else:
                results.append("after exit observed")
    return results


def inspect(data):
    swaps, rows = data["swaps"], data["rows"]
    require(positive(swaps) and swaps >= 2 and len(rows) == swaps and
            len(data["processes"]) == swaps + 1, "incomplete swaps")
    require(data["clients"] == 24 and data["server"] in ("C#", "Blood", "Rattle"), "wrong profile")
    builds = data["builds"]
    files = 2 if data["server"] == "C#" else 1
    require(set(builds) == {"o", "n"} and all(len(values) == files for values in builds.values())
            and all(re.fullmatch("[0-9a-f]{64}", digest) for values in builds.values() for digest in values),
            "invalid build identities")
    fresh = 0
    for i, row in enumerate(rows):
        for field in ("swap", "connections", "old_handlers", "new_handlers", "old_replies", "new_replies",
                      "fresh_unanswered", "get_unanswered", "post_unanswered", "connect_errors",
                      "wrong_replies", "refused_connections", "gap_connections"):
            require(type(row[field]) is int and row[field] >= 0, "invalid count")
        require(row["swap"] == i and row["server"] == data["server"] and row["queued_reply"] == "no"[i % 2]
                and row["stop_result"] == "Drained" and row["first_reply_ms"] is not None
                and row["final_stop_result"] == ("Drained" if i == swaps - 1 else ""), "incomplete handover")
        require(row["fresh_unanswered"] >= fresh, "fresh total")
        fresh = row["fresh_unanswered"]

    final = rows[-1]
    require(len(data["connections"]) == final["connections"], "connection count")
    require(fresh == sum(c[2] is None for c in data["connections"]), "unanswered connection count")
    results = classify(data)
    require(len(results) - results.count("answered") == sum(r["post_unanswered"] for r in rows),
            "unanswered total")
    return results, fresh


def summary(data):
    results, fresh = inspect(data)
    outcomes = Counter(results)
    print(data["server"], data["swaps"], "swaps", len(data["attempts"]), "POSTs",
          dict(outcomes), "unanswered first requests", fresh, flush=True)
    # Surface individual outcomes even if the same loss also broke the old
    # aggregate checks. All original failures still count against the run.
    if outcomes["effect without reply"]:
        print("Recorded without a reply", [i for i, result in enumerate(results, 1)
                                           if result == "effect without reply"], flush=True)
    require(data["missed"] == [], "original rollout checks failed")
    require(not any(row[k] for row in data["rows"] for k in ("connect_errors", "wrong_replies",
                                                             "refused_connections")), "wire check failed")
    final = data["rows"][-1]
    require(all(final[k + "_handlers"] == final[k + "_replies"] for k in ("old", "new")), "handler totals")
    require(fresh == 0, "unanswered first request")
    require(not outcomes["effect without reply"], "application effect without a validated reply")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", nargs="+", type=Path)
    for path in parser.parse_args().archives:
        summary(read(path))
