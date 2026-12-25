"""Check the full matrix and account for the change in managed bytes per connection."""
import argparse
import csv
from itertools import product
from pathlib import Path
from statistics import median

from measure import HERE, REVISIONS

CASES = [(0, "fixed"), (3, "fixed"), (3, "chunked"), (65536, "fixed"), (65536, "chunked")]
BATCHES = (1, 2, 16)
MODES = ("buffered", "reader")
BUDGETS = ("default", "shared")


def read(path, revisions=REVISIONS, *, shared_base=False):
    values, sizes = {}, {}
    expected = {(build, size, framing, batch, mode, budget)
                for build, (size, framing), batch, mode, budget in
                product(revisions, CASES, BATCHES, MODES, BUDGETS)
                if shared_base or build != "base" or budget == "default"}
    with path.open() as file:
        for row in csv.DictReader(file):
            build, batch, trial = row["build"], int(row["batch"]), int(row["trial"])
            key = build, int(row["bytes"]), row["framing"], batch, row["mode"], row["budget"]
            if key not in expected or row["requests"] != "256" or trial not in (1, 2, 3):
                raise ValueError(row)
            samples = values.setdefault(key, {})
            size = int(row["options_bytes"])
            if trial in samples or sizes.setdefault(build, size) != size:
                raise ValueError(row)
            samples[trial] = int(row["managed_bytes"]) / (256 // batch)
    if values.keys() != expected or any(len(samples) != 3 for samples in values.values()):
        raise ValueError("Incomplete comparison")
    print(f"{len(values)} combinations, three launches each")
    print("Largest within-case spread in bytes/connection:",
          max(max(v.values()) - min(v.values()) for v in values.values()))
    print("ServerOptions bytes:", sizes)
    return {k: median(v.values()) for k, v in values.items()}, sizes


def report(path):
    values, sizes = read(path)
    # Estimate fixed costs from the controls. Estimate the charge from one
    # request, then predict the two- and sixteen-request cases independently.
    options = sizes["candidate"]
    growth = sizes["budget"] - sizes["base"]
    private = (values["budget", 0, "fixed", 1, "buffered", "default"] -
               values["budget", 0, "fixed", 1, "buffered", "shared"])
    wire = (values["lifetime", 0, "fixed", 1, "reader", "default"] -
            values["budget", 0, "fixed", 1, "reader", "default"])
    charge = (values["lifetime", 3, "fixed", 1, "buffered", "default"] -
              values["budget", 3, "fixed", 1, "buffered", "default"] - wire)
    print(f"Per connection: #28 options +{growth}, private buffered budget +{private:g}, "
          f"#32 wire +{wire:g}, #36 saved {options}")
    print(f"Per nonempty buffered request: #32 +{charge:g}")
    for (size, framing), batch, mode, budget in product(CASES, BATCHES, MODES, BUDGETS):
        def cost(build, policy=budget):
            return values[build, size, framing, batch, mode, policy]

        buffered = mode == "buffered"
        expected = {
            "budget": growth + (private if buffered and budget == "default" else 0),
            "lifetime": wire + (batch * charge if buffered and size else 0),
            "candidate": -options,
        }
        previous = cost("base", "default")
        for build, delta in expected.items():
            current = cost(build)
            if current - previous != delta:
                key = build, size, framing, batch, mode, budget
                raise ValueError(f"{key}: observed {current - previous}, predicted {delta}")
            previous = current
    print("All median allocation deltas agree.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", nargs="?", type=Path, default=HERE / "samples.csv")
    report(parser.parse_args().csv)
