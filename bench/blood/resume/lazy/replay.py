"""Replay the saved work, quota boundary and both plain launch orders."""
import gzip
import hashlib
import json
from unittest.mock import patch

from .run import ARMS, BASE, HERE, baseline, pair, previous, require, timing

TRACE = "6b3c861a66e33ad9395c7426fc80b3f707031cf6c055b540ef0cb5dce415ce91"
PLAIN = {
    "copy": "09e2c42f17471ff78f1c699d170dd7fd70c5334f8131c2cb52dbcb52f3d9ed9c",
    "lazy": "435d89a5e1d5f667238bb51a038d324617d8251780d1b98d20879e454da26c0d",
}
LOAD = "8fdbe841a161ee7c2ca60f954884a667f85f08db9c3da21930d35e6b8d85970d"
EVENTS = "58a36abc80513291e1bd42e399e7fc8e2bb0bcc91b60227569ff2bbafa6c1a37"


def events():
    data = gzip.decompress((HERE/"events.jsonl.gz").read_bytes())
    require(hashlib.sha256(data).hexdigest() == EVENTS, "capture changed")
    return [json.loads(line) for line in data.splitlines()]


def work(rows):
    reference = baseline.replay.archive(baseline.HERE)
    baseline.check(reference)
    expected = [dict(r, variant="lazy", binary=TRACE) for r in reference if r["variant"] == "packed"]
    require(rows == expected, "different saved work")
    cuts = [e for row in rows for e in row["events"]]
    return len(cuts), sum(e[4] for e in cuts), sum(e[9] for e in cuts), max(e[10] for e in cuts)


def quota(rows):
    require([(r["arm"], r["trace"]) for r in rows] ==
            [("lazy", True), *[(a, False) for a in ARMS]], "order")
    # The 99th partial head has an LF at index 58. Its pipelined
    # successor begins with P, then receives the remaining 61 bytes.
    paused = [[0, 0, 62, 59, 4, 1, 0, 368, 376, 62, 64],
              [0, 0, 1, 0, 0, 1, 1, 368, 376, 1, 64],
              [1, 0, 62, 59, 4, 1, 0, 368, 376, 0, 64]]
    for r in rows:
        binary = TRACE if r["trace"] else PLAIN[r["arm"]]
        require(r["pin"] == BASE and r["binary"] == binary, "quota build")
        require(r["paused"] == (paused if r["trace"] else []), "quota pause")
        require(r["replies"] == 100 and r["closes"] == [100] and r["eof"] is True, "final response")


def samples(data):
    for group in data.values():
        for row in group:
            require(row["binary"] == PLAIN[timing.BUILD[row["arm"]]], "ordinary build")
            if row["case"] == "prompt":
                require(row["load"] == LOAD, "client build")
                require(397 <= row["dials"] <= 403, "request accounting")
    with patch.object(timing, "archive", return_value=data):
        return baseline.measurements(HERE)


if __name__ == "__main__":
    print("suspensions, LF comparisons, handoff bytes and peak capacity", work(events()))
    quota(timing.read(HERE/"quota.jsonl"))
    print("three final responses at 100 and EOF")
    print("Inherited cursor and cursorRepeat labels refer to lazy.")
    with pair():
        previous.summarize(samples(timing.archive(HERE)))
