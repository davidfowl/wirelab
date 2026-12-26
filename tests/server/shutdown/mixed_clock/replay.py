"""Require both witnesses to the same mixed-writer observation in each load condition."""
import json
from pathlib import Path

RESULTS = Path(__file__).with_name("trials.jsonl")
SECOND = 1_000_000_000
BODY = 16 * 1024 * 1024
MISMATCH = "host control expected b'written 2', got b'interrupted 3'"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def ordered(*times):
    require(all(type(t) is int and t > 0 for t in times) and list(times) == sorted(times),
            "missing or unordered timestamps")


def check(row):
    hold, start, clock = row["hold"], row["start"], row["clock"]
    a, b, c = row["writers"]
    reads, verdict = row["reads"], row["verdict"]
    names, times = zip(*row["lines"])
    require(hold in ("none", "report", "check"), "unknown control")
    require(clock["frequency"] == SECOND, "incompatible clocks")
    require(names[0] == "draining" and names[4] == "stopped TimedOut 0", "host lifecycle")
    ordered(start, clock["arm"], clock["armed"], *times)
    ordered(start + 950_000_000, clock["callback"], times[4])
    for i, writer in enumerate((a, b, c), 1):
        status = ("written" if writer["written"] else "interrupted") + f" {i}"
        require(status in names[1:4], "report disagrees with task")
        ordered(clock["arm"], writer["transport"], writer["returning"], writer["observed"],
                writer["printing"], writer["printed"], times[4])
        # Console.WriteLine may wake the observer before returning.
        ordered(writer["printing"], times[names.index(status)])
    require(a["sent"] == a["written"] == 0 and a["cancelled"] == 1, "writer 1 was paused")
    require(b["sent"] == 1 and b["transport"] < start + SECOND, "late or unsuccessful send")
    require(reads["2"]["bytes"] == BODY, "missing full body")
    ordered(times[0], reads["2"]["resume"], reads["2"]["last"], start + SECOND)
    for peer, reader in reads.items():
        # ProduceAsync must retire the busy write before the socket closes.
        ordered(row["writers"][int(peer) - 1]["returning"], reader["eof"])
        ordered(reader["resume"], reader["first"], reader["last"], reader["eof"])
    ordered(reads["2"]["eof"], times[1])

    if hold == "none":
        require(names[1:4] == ("written 2", "written 3", "interrupted 1")
                and names[5:] == ("ready", "stopped Drained 0"), "ordinary order or restart")
        require(b["sent"] == c["sent"] == b["written"] == c["written"] == 1
                and b["cancelled"] == c["cancelled"] == 0, "ordinary write")
        ordered(times[1], reads["3"]["resume"], reads["3"]["eof"], times[2], start + SECOND)
        ordered(times[4], reads["1"]["resume"])
        require(set(reads) == {"1", "2", "3"} and 0 < reads["1"]["bytes"] < BODY
                and verdict["bodyBytes"] == [reads["1"]["bytes"], BODY, BODY]
                and reads["3"]["bytes"] == BODY, "ordinary payloads")
        require(verdict["restart"] is True and "error" not in verdict
                and 950 <= verdict["stop_ms"] <= 2000, "portable verdict")
        # The independent portable stopwatch starts just before our send marker.
        for stamp, ms in zip([times[4]] + [reads[k]["eof"] for k in "123"],
                             [verdict["stop_ms"]] + verdict["reader_eof_ms"], strict=True):
            require((stamp - start) / 1e6 <= ms + 0.051, "portable timing")
        return

    require(verdict == {"error": MISMATCH} and names[1] == "interrupted 3"
            and len(names) == 5 and set(reads) == {"2"}, "wrong control outcome")
    require(c["sent"] == c["written"] == 0 and c["cancelled"] == 1, "writer 3 was paused")
    ordered(c["printed"], min(a["printing"], b["printing"]))
    if hold == "report":
        require(b["written"] == 1 and b["cancelled"] == 0, "expected successful writer")
        ordered(b["observed"], start + SECOND, b["printing"])
    else:
        require(b["written"] == 0 and b["cancelled"] == 1, "expected cancelled writer")
        ordered(b["transport"], start + SECOND, b["returning"])


def replay(path=RESULTS):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    require(rows and len(rows) % 6 == 0, "missing matched trials")
    for i, row in enumerate(rows):
        pair = i // 6 + 1
        require(row["cpu"] == rows[0]["cpu"] and row["pair"] == pair
                and row["busy"] is ((i % 6 >= 3) == (pair % 2 == 1))
                and row["hold"] == ("none", "report", "check")[i % 3], "unmatched trial")
        check(row)
    return rows


if __name__ == "__main__":
    print(f"{len(replay())} mixed shutdown trials checked")
