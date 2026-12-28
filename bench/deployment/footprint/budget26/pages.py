"""Explain the median PSS using the same two launches for every page category."""
from statistics import median

from .factors import report as factors
from .paced import report as paced
from ..report import require

KEYS = ("Pss", "Pss_Anon", "Pss_File", "Pss_Shmem")


def middle(samples):
    # Sorting each column independently would describe different processes.
    # Keep the observed total and its components together. Break ties by batch.
    pairs = sorted(samples.items(), key=lambda item: (item[1]["Pss"], item[0]))
    n = len(pairs)
    require(n >= 2 and n % 2 == 0, "expected complete paired rounds")
    left, right = pairs[n // 2 - 1:n // 2 + 1]
    return (left[0], right[0]), tuple((left[1][k] + right[1][k]) / 2 for k in KEYS)


def checkpoints(rows):
    # Use the eight distinct settings. Batch zero contains only GC probes.
    batches = range(1, 5)
    for index in range(factors.run.GROUPS + 1):
        arms = {}
        for arm in factors.run.ARMS:
            launches = [rows[b, arm] for b in batches]
            points = [r["cycles"][index]["end"] if index < factors.run.GROUPS else r["empty"]
                      for r in launches]
            arms[arm] = middle({b: p["pss"] for b, p in zip(batches, points, strict=True)})
        lowest = min(values[0] for _, values in arms.values())
        for arm, (batches_used, values) in arms.items():
            if values[0] == lowest:
                yield index + 1 if index < factors.run.GROUPS else "drain", arm, batches_used, values


def paired(rows, lanes):
    by_arm = {(r["batch"], r["server"]): r["end"] for r in rows if r["senders"] == lanes}
    deltas = {}
    for b in range(1, 7):
        candidate, nginx = by_arm[b, "combined2"], by_arm[b, "nginx"]
        deltas[b] = {k: candidate[k] - nginx[k] for k in KEYS}
    return deltas


def breakdown(values):
    # smaps_rollup rounds KiB per category and per process. Retain
    # any difference even when it changes sign on subtraction.
    return (*values, values[0] - sum(values[1:]))


def report():
    # Replay the original order, identity, clock, peer and PSS checks first.
    trials, _ = factors.load(factors.HERE)
    rows, _ = paced.read(paced.HERE)
    print("turnover, minimum median KiB, middle batches and", *KEYS, "remainder")
    for stage, arm, batches, values in checkpoints(trials):
        print(stage, arm, batches, *breakdown(values))
    print("paced, senders, middle batches and KiB", *KEYS, "remainder")
    for lanes in (4, 1000):
        for arm in ("combined2", "nginx"):
            samples = {r["batch"]: r["end"] for r in rows if r["server"] == arm and r["senders"] == lanes}
            batches, values = middle(samples)
            print(lanes, arm, batches, *breakdown(values))
        gaps = paired(rows, lanes)
        batches, values = middle(gaps)
        print(lanes, "paired gap", batches, *breakdown(values))
        for k in KEYS:
            changes = [v[k] for v in gaps.values()]
            print(k, "paired min / median / max", min(changes), median(changes), max(changes))


if __name__ == "__main__":
    report()
