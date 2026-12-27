"""Check the measured wait chain against both builds and the separate GC graph."""
import argparse
import json
from pathlib import Path

from bench.scale.idle.report import require
from ..report import PINS, SIZE, SPARE, WAVES, check, check_graph, read, schedule

HERE = Path(__file__).resolve().parent
CHAIN = (("Fill", 104), ("RequestLine", 96), ("Session", 448),
         ("RunSessionAsync", 112), ("Serve", 160), ("ConnectionSlot", 128))


def expected(pin, phase):
    chain = list(CHAIN)
    if pin == PINS[1]:
        chain.pop(1)
    if phase == "closed":
        chain = chain[-1:]
    return {name: (size, after, SIZE if name != "ConnectionSlot" else SIZE + SPARE)
            for (name, size), (after, _) in zip(chain, chain[1:] + [("outside", 0)])}


def load(path=HERE):
    return [json.loads(line) for line in (path / "methods.jsonl").read_text().splitlines()]


def validate(rows, reference):
    check(reference)
    require([(r["batch"], r["phase"], r["pin"]) for r in rows] == list(schedule()), "order")
    for row, original in zip(rows, reference):
        check_graph(row)
        require(all(row[k] == original[k] for k in ("library", "app", "config", "client")), "identity")
        require(row["checked"] == SIZE * WAVES, "incomplete workload")
        owners = row["owners"]
        require(all(type(value) is int and value >= 0 for value in owners.values()), "owner counts")
        require(sum(owners[k] for k in ("inputs", "outputs", "splitLines", "other", "pooled"))
                == owners["buffers"] == row["groups"]["arrays8216"]["Count"], "buffer totals")
        wires = owners["wires"]
        require(wires == row["groups"].get("wire", {}).get("Count", 0)
                == (SIZE if row["phase"] == "open" else 0), "held peers")
        require(row["groups"]["slots"]["Count"] == SIZE + SPARE, "slots")
        methods = row["methods"]
        actual = {m["Name"]: (m["Size"], m["Next"], m["Count"]) for m in methods}
        require(len(actual) == len(methods), "duplicate method")
        require(actual == expected(row["pin"], row["phase"]), "unexpected wait chain")
        for name, size in CHAIN:
            count = actual[name][2] if name in actual else 0
            require(row["continuations"].get(str(size), 0) == count, "GC graph disagreement")


def discrepancies(rows):
    # Show failures of the earlier ownership observations separately.
    for row in rows:
        o = row["owners"]
        if o["disposed"] + 1 + o["wires"] != o["sockets"]:
            yield row, "socket disposal mismatch"
        if o["pooled"] != o["buffers"]:
            yield row, f'{o["other"]} unclassified arrays, {o["buffers"] - o["pooled"]} outside observed pool'


def show(rows, reference):
    validate(rows, reference)
    for row in rows:
        amount = sum(m["Size"] * m["Count"] for m in row["methods"] if m["Name"] != "ConnectionSlot")
        print(row["batch"], row["pin"][:8], row["phase"], amount, "bytes excluding slots")
    for row, problem in discrepancies(rows):
        print("Unresolved", row["batch"], row["pin"][:8], row["phase"], problem)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", help="work directory with both captures")
    args = parser.parse_args()
    if args.root:
        show(load(args.root), read(args.root))
    else:
        for path in (HERE, HERE / "repeat"):
            print(path.name)
            show(load(path), read())
