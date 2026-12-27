"""Join collector visits, handler returns, credit readings and native memory records."""
from .capture import ARMS, HERE, credit, plan
from ..replay import projected, records, verify

PINS = {
    "early": "f62067325672d7df8990223c475df79cda4f00c23c49a42e5c03acf30093d110",
    "defer": "1c2e93fe192904c80e27775045f17af871f81b805f889f1601f0db3235ce6ef9",
}
BODIES = {credit.FIXED: "fixed", credit.LARGEST: "chunks"}


def visits(row):
    # One upload of each charge in a fresh process. A finished vector goes
    # by value into /sum. The synchronous handler returns before a refund.
    previous, completed, returned = {}, {}, []
    cuts = {name: [] for name in credit.SIZES}
    for line in row["visits"]:
        kind, charge, owner, *fields = line.split()
        name = BODIES[int(charge)]
        worker = int(owner)
        if not 0 <= worker < row["workers"]:
            raise ValueError("worker out of range")
        if kind == "returned":
            if fields or name in returned or completed.get(name) != worker:
                raise ValueError("wrong handler return")
            returned.append(name)
            continue
        if kind != "visit" or name in completed:
            raise ValueError("unexpected visit")
        start, before, size, after, done = map(int, fields)
        credit.equal((start, before), previous.get(name, (0, 0)), "handoff")
        if not (start <= size <= credit.SIZES[name] and after >= max(before, size) and done in (0, 1)):
            raise ValueError("invalid vector")
        previous[name] = size, after
        cuts[name].append((size, after, worker))
        if done:
            credit.equal(size, credit.SIZES[name], "incomplete body")
            completed[name] = worker
    order = [row["first"], "fixed" if row["first"] == "chunks" else "chunks"]
    credit.equal(returned, order, "handler order")
    if row["workers"] == 1 or row.get("pause_ms"):
        for body in cuts.values():
            if not any(n == 8192 for n, _, _ in body[:-1]):
                raise ValueError("missing parked prefix")
    return cuts


def audit(rows, reverse, wait, proof):
    last = [0, 0, 0]
    results = []
    for row, (arm, workers, first) in zip(rows, plan(reverse, wait), strict=True):
        credit.equal((row["name"], row["arm"], row["workers"], row["first"], row.get("pause_ms")),
                     ("Rattle", arm, workers, first, 150 if wait else None), "trial plan")
        credit.equal(row["hashes"], [PINS[arm]], "native digest")
        credit.check(row)
        start, finish = row["client"]
        if start[0] <= last[0] or any(x < y for x, y in zip(start, last, strict=True)):
            raise ValueError("client reversed")
        if wait and finish[0] - start[0] < 150_000_000:
            raise ValueError("missing pause")
        last = finish
        offset = 4 if first == "fixed" else 6
        credit.equal(row["free"], proof[:4] + [proof[3]] + proof[offset:offset+2], "Lean projection")
        results.append(visits(row))
    return results


def report(label, reverse, proof):
    for wait in (False, True):
        rows = records(HERE / (label + ("-wait" if wait else "") + ".jsonl"))
        for row, result in zip(rows, audit(rows, reverse, wait, proof), strict=True):
            for name, cuts in result.items():
                prefix = [c for n, c, _ in cuts if n == 8192]
                print(label, row["arm"], row["workers"], row["first"], row.get("pause_ms", 0),
                      name, prefix, cuts[-1][1], [i for _, _, i in cuts])
    for arm in ARMS:
        data = verify(HERE / f"{label}-{arm}", PINS[arm], reverse != (arm == "defer"))
        for r in data:
            print(label, arm, *(f"{k}={r[k]}" for k in (
                "work", "served", "growth", "cold_miss", "peak", "ceiling_kib", "over_plan",
                "cpu_us", "p99_ms", "driver_ns", "queued_ns")))


if __name__ == "__main__":
    projection = projected()
    report("first", False, projection)
    report("review", True, projection)
