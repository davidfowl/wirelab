"""Bound receipt changes between session entry and the front socket's first write."""
from statistics import median

from .replay import HERE, direction, needed
from .session import replay

SCENARIOS = ("observed", "to_handler", "to_write", "session_cap",
             "session_write", "accept_cap", "accept_write")


def gaps(t, target, combined):
    accepted, session, front, write, reply = (t[k] for k in ("accepted", "session", "front", "write", "reply"))
    if not 0 <= accepted <= session <= front <= write <= reply or not 0 <= target <= combined:
        raise ValueError("invalid front timeline")
    return (0, front - session, write - front, max(0, write - session - target),
            write - session, max(0, write - accepted - combined), write - accepted)


def block(candidate, controls, cases):
    a, b = (median(t["reply"] for t in ts) for ts in controls)
    target, combined = (min(median(t["write"] - t[start] for t in ts) for ts in controls)
                        for start in ("session", "accepted"))
    adjusted = []
    counts = [0] * len(SCENARIOS)
    for t, _ in candidate:
        reader = max(0, t["receive"])
        reply = t["reply"]
        minimum = needed(reply, reader, a, b)
        savings = gaps(t, target, combined)
        adjusted.append([max(reader, reply - gap) for gap in savings])
        for i, gap in enumerate(savings):
            win = minimum is not None and minimum <= gap
            counts[i] += win
            cases.append(((reply, reader, a, b, gap), win))
    if len(adjusted) != 25:
        raise ValueError("expected 25 launches")
    wins = [direction(median(times), a, b) == "later" for times in zip(*adjusted, strict=True)]
    if wins != [n >= 13 for n in counts]:
        raise ValueError("minimum and median disagree")
    return wins


if __name__ == "__main__":
    print("series queue reader", *SCENARIOS)
    for name in ("first", "review"):
        for key, result in sorted(replay(HERE.parent / (name + ".jsonl"), compare=block).items()):
            print(name, *key, *result)
