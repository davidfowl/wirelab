"""Bound the seven first GET misses from #272 using only archived observations."""
from pathlib import Path
from typing import NamedTuple

from ..receipts.replay import inspect, read, require

SAMPLES = Path(__file__).resolve().parents[1] / "receipts" / "samples"


class Miss(NamedTuple):
    connection: int
    client: int
    swap: int
    direction: str
    opened_ns: int
    next_connection: int
    reopened_ns: int
    report_ns: int


def misses(data):
    """Check the historical schedule. All offsets use the supervisor's stop request."""
    inspect(data)
    require(not data["missed"] and not any(row["wrong_replies"] for row in data["rows"]),
            "other rollout failures")
    connections = data["connections"]
    posts = {attempt[0] for attempt in data["attempts"]}
    found = []
    for number, (client, opened, first, _) in enumerate(connections, 1):
        if first is not None:
            continue
        # This driver only attempted GET and POST. Every POST had an ID.
        require(number not in posts, "unanswered POST")
        windows = [(i, process) for i, process in enumerate(data["processes"][:-1])
                   if process["stop"] < opened < process["end"]]
        require(len(windows) == 1, "connect outside swap stop window")
        swap, process = windows[0]
        # Traffic.client waits for the previous exchange to end before it
        # reconnects. This gives a bound, never the actual time of the loss.
        successor = next((i for i in range(number, len(connections)) if connections[i][0] == client), None)
        require(successor is not None, "same client never reconnected")
        reopened = connections[successor][1]
        require(opened < reopened < process["end"], "reconnect outside stop window")
        stop = process["stop"]
        direction = "replace" if process["who"] == "o" else "rollback"
        found.append(Miss(number, client, swap, direction, opened - stop, successor + 1,
                          reopened - stop, process["end"] - stop))
    return found


def main():
    print("First GET misses. Times in ms after supervisor stop request. Swap index starts at 0.")
    print("archive        conn client swap direction    open  next  reopen  report")
    count = total = 0
    for path in sorted(SAMPLES.glob("*.jsonl")):
        data = read(path)
        total += len(data["connections"])
        for m in misses(data):
            count += 1
            print(f"{path.stem:14} {m.connection:4} {m.client:6} {m.swap:4} {m.direction:8} "
                  f"{m.opened_ns / 1e6:7.2f} {m.next_connection:5} {m.reopened_ns / 1e6:7.2f} "
                  f"{m.report_ns / 1e6:7.2f}")
    require((count, total) == (7, 3051), "historical sample changed")
    print(f"{count} of {total} connections. The client observed each miss by its next connect completion.")
    print("Actual send, accept, admission gate, dispatch, close and exact failure times remain unknown.")


if __name__ == "__main__":
    main()
