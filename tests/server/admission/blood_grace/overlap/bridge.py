"""Match the TLC choice prefix and released set to the logged double closures."""
from ...blood_timing.replay import events, require, stamp
from .model import explore
from .report import HERE, OLD, YOUNG, MS, replay


def projection(row):
    peers = events(row["events"])
    # Abstract each sample to before/after the older worker's threshold.
    cutoff = next(e.value for e in peers[OLD] if e.name == "selected") + 300 * MS
    names = {OLD: "answered", YOUNG: "silent"}
    order = sorted(row["closed"], key=lambda k: stamp(peers[k], "selected"))
    return [(150 if stamp(peers[k], "selected") < cutoff else 300, names[k]) for k in order]


def compare(rows, steps):
    expected = [(after[0], next(iter(after[1] - before[1])))
                for before, after in zip(steps, steps[1:]) if after[1] != before[1]]
    examples = [r for r in rows if r["arm"] == "ranked" and len(r["closed"]) == 2]
    require(examples, "no live double closure")
    for row in examples:
        observed = projection(row)
        require(observed == expected, "different order around the threshold")
        require({name for _, name in observed} == steps[-1][3], "different releases")
    print(len(examples), "histories matched the selection order and released set")


if __name__ == "__main__":
    compare(replay(HERE / "results.jsonl"), explore("ranked", "INVARIANT OneRelease"))
