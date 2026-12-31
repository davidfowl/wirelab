"""Check both adapters in a direct port handoff and export the order for Vigil."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EVIDENCE = ROOT / "evidence/server_build"
# The original driver calls the draining process current and its successor
# previous, including when the successor is the newer build.
BUILDS = {"current": "b0365fd0", "previous": "36afed90"}
PROGRAMS = {"dotnet": ("Checks.dll", "Http11.dll"), "blood": ("checks",), "rattle": ("handler_checks",)}
TRACE = ROOT / "spec/vigil/traces/rebind_drain.trace"


def check(row, builds=BUILDS):
    lang = row["server"]
    if "failure" in row or row["restarts"] != 2:
        raise ValueError("incomplete rehearsal")
    for role in ("current", "previous"):
        record = EVIDENCE / builds[role] / f"{lang}.json"
        files = json.loads(record.read_text())["files"]
        expected = {Path(k).name: v for k, v in files.items() if Path(k).name in PROGRAMS[lang]}
        if set(expected) != set(PROGRAMS[lang]) or row[role] != expected:
            raise ValueError("wrong adapter")
        for field in ("rssKiB", "threads", "descriptors"):
            value = row["overlap"][role].get(field)
            if type(value) is not int or value <= 0:
                raise ValueError("missing overlap sample")
    for stage in ("beforeStopQueued", "afterGetQueued"):
        queues = row[stage]
        if len(queues) != 2 or not all(q > 0 for q in queues):
            raise ValueError("missing blocked writer")
    if row["graceMs"] != 5000 or not 0 < row["firstGetMs"] < row["stopMs"] <= 6000:
        raise ValueError("stop budget")
    earliest = round(row["firstGetMs"], 1)
    for writer, number in zip(row["writers"], (2, 1), strict=True):
        if (writer["id"], writer["bytes"], writer["host"]) != (number, 16 * 1024**2, f"written {number}"):
            raise ValueError("writer delivery or report")
        # EOF times are rounded to the nearest tenth of a millisecond.
        if not earliest <= writer["eofMs"] <= round(row["stopMs"], 1):
            raise ValueError("writer outside drain or out of order")
        earliest = writer["eofMs"]
    sockets = row["sockets"]
    if sockets["paused"]["distinct"] - sockets["ready"]["distinct"] != 3:
        raise ValueError("expected three additional sockets")


def marks(rows, builds=BUILDS):
    lines = ["-- #463. Ticks index observations. Elapsed times are in results.jsonl."]
    for row, lang in zip(rows, PROGRAMS, strict=True):
        if row["server"] != lang:
            raise ValueError("unexpected adapter order")
        check(row, builds)
        lines.extend([f'trace "{lang} same-port rollback"', "  from scenario 1 seed 0",
                      "  observes grant, blocked, draining, refused, bound, answered, uploaded, written, drained",
                      "  expect holds"])
        lines.extend(f"  {event} {n}" for n, event in enumerate(row["events"]))
        lines.append("")
    return "\n".join(lines)


def records(path=HERE / "results.jsonl"):
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    print(marks(records()), end="")
