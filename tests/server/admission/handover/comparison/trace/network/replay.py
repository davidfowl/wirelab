"""Validate the calibrated traffic and replay native and client events together."""
import argparse
import gzip
import json
from pathlib import Path

from ..capture import DIRECT
from ..replay import pending_stage, replay
from .calibrate import MS, SAMPLES, validate

HERE = Path(__file__).parent
NATIVE = "3a9867c7690253ca808200f9b9ae3e17dfb7d8ef5e6b050e5bc374f93c2aff3b"


def packets(queue):
    if (queue["kind"] != "netem" or queue["root"] is not True or queue["limit"] != 1000
            or queue["delay_s"] != .010 or queue["jitter"] != 0 or queue["drops"] != 0
            or type(queue["packets"]) is not int or queue["packets"] < 0):
        raise ValueError("wrong queue, loss or delay")
    return queue["packets"]


def unfinished(trial):
    # Retain every deadline outcome, including clients with an earlier
    # success. Do not assume a completed connect means an accepted socket.
    for index, history in enumerate(trial["attempts"]):
        for item in history:
            if item["result"] != "pending":
                continue
            peer = item["peer"]
            times = {k: item[k] for k in ("begin", "due", "write", "drained", "end") if k in item}
            for kind, other, when in trial["events"]:
                if peer == other and (kind in ("accept", "held") or
                                      (kind == "request" and when >= item.get("write", item["end"]))):
                    times[kind] = when
            yield dict(client=index, phase=item["phase"], stage=pending_stage(item),
                       **{k: round(v / MS, 3) for k, v in times.items()})


def read(lines, native=NATIVE):
    records = iter(map(json.loads, lines))
    header = next(records, None)
    if not header or header["native"] != native or not header["kernel"]:
        raise ValueError("missing or different native build or guest")
    baseline = validate(header["undelayed"], delayed=False)
    prior = 0
    rows = []
    order = ((seed, mode, count) for seed in (1, 2) for mode, count in DIRECT)
    for key, record in zip(order, records, strict=True):
        trial = record["trial"]
        if (trial["seed"], trial["mode"], trial["clients"]) != key or "summary" not in trial:
            raise ValueError("missing, duplicate or reordered trial")
        before = validate(record["before"])
        after = validate(record["after"])
        start, end = packets(record["start"]), packets(record["end"])
        # Each calibration sends one independent datagram per sample in
        # each direction. The first trial has no previous after-calibration.
        if start - prior < SAMPLES * (4 if rows else 2):
            raise ValueError("missing calibration traffic")
        result = replay(trial)
        if end <= start or end - start < 2 * result["ok"]:
            raise ValueError("missing HTTP traffic")
        if trial["summary"]["elapsed_ms"] < 5000:
            raise ValueError("short observation")
        prior = end
        rows.append(dict(seed=key[0], clients=key[2], before=before, after=after,
                         packets=end-start, result=result, waiting=list(unfinished(trial))))
    return baseline, rows


def report(path, native=NATIVE):
    with gzip.open(path, "rt") as stream:
        baseline, rows = read(stream, native)
    print(path.name, "undelayed median ns", baseline)
    for row in rows:
        print(row["seed"], row["clients"], "packets", row["packets"],
              "median ns", row["before"], row["after"], row["result"])
        for pending in row["waiting"]:
            print("  pending ms", pending)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", nargs="*", type=Path, default=[HERE / "packets.jsonl.gz", HERE / "review.jsonl.gz"])
    parser.add_argument("--native", default=NATIVE, help="expected SHA-256 for an independently rebuilt executable")
    args = parser.parse_args()
    for path in args.traces:
        report(path, args.native)
