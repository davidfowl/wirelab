"""Check the pinned pair, then keep setup and GET observations separate."""
from . import phase, run
from .run import HERE, require, timing

BUILDS = {
    "cursor": "a5a1d277c2b62e90dec9c26ae9878386eded9a66e4f122b27a471025824d9dc7",
    "packed": "2846619338990bc2c79a7540b6241eef9370e0fb5e8eba70609288c4f23657fb",
}
LOAD = "8fdbe841a161ee7c2ca60f954884a667f85f08db9c3da21930d35e6b8d85970d"


def check(data):
    for group in data.values():
        for row in group:
            arm = run.BUILDS.get(row["arm"])
            require(arm and row["binary"] == BUILDS[arm], "wrong binary")
            if row["case"] == "prompt":
                require(row["load"] == LOAD, "client build")
    return run.check(HERE, data)


def batches():
    for name in ("first", "reverse"):
        rows = timing.read(HERE / (name + ".jsonl.gz"))
        phase.check(rows, BUILDS, name == "reverse")
        yield name, rows


if __name__ == "__main__":
    samples = check(timing.archive(HERE))
    for name, rows in batches():
        for row in rows:
            print(name, row["layout"], "ms", {k: round(v / 1e6, 3) for k, v in phase.metrics(row).items()})
    print("In the inherited report: copy/repeat = separate cursor, cursor/cursorRepeat = packed.")
    with run.layouts():
        run.previous.summarize(samples)
