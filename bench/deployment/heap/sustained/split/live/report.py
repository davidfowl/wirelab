"""Check graph totals and compare per-object sizes with the grouped tool report."""
from argparse import ArgumentParser
import json
from pathlib import Path

from bench.scale.idle.report import require

HERE = Path(__file__).parent
PHASES = ("ready", "cold", "both", "closed", "stock", "wait")


def check(row, previous=None):
    groups = row["groups"]
    for key, field in (("bytes", "Bytes"), ("nodes", "Count")):
        values = [g[field] for g in groups.values()]
        require(all(type(n) is int and n >= 0 for n in values) and sum(values) == row[key],
                "unreconciled graph")
    counts = row["continuations"]
    require(all(int(k) > 0 and type(n) is int and n > 0 for k, n in counts.items()),
            "invalid continuation histogram")
    require(sum(counts.values()) == groups["continuations"]["Count"] and
            sum(int(k) * n for k, n in counts.items()) == groups["continuations"]["Bytes"],
            "wrong continuation sizes")
    arrays = groups.get("arrays8216", {"Bytes": 0, "Count": 0})
    require(arrays["Count"] * 8216 == arrays["Bytes"], "wrong byte array sizes")
    if previous:
        require(row["bytes"] == previous["live"] and groups["wire"]["Count"] == previous["wires"],
                "different live graph")
        require(arrays["Count"] + groups.get("otherInBucket", {}).get("Count", 0) == previous["arrays"],
                "different array bucket")


def replay(path):
    data = json.loads(path.read_text())
    original = json.loads((path.parent / "profiles.json").read_text())
    require(set(data) == set(PHASES), "incomplete graph set")
    for name in PHASES:
        row = data[name]
        check(row, original.get(name, {}).get("sample"))
        require(row["groups"].get("wire", {}).get("Count", 0) ==
                (0 if name in ("ready", "closed") else 1000), "wrong connection count")
    return data


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=HERE.parent / "live.json")
    data = replay(parser.parse_args().path)
    print("bytes", *PHASES)
    for key in sorted({k for r in data.values() for k in r["groups"]}):
        print(key, *(data[k]["groups"].get(key, {}).get("Bytes", 0) for k in PHASES))
    print("total", *(data[k]["bytes"] for k in PHASES))
