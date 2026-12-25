"""Isolate the C# per-request charge and handler wrapper in the hosted probe."""
import argparse
from itertools import product
from pathlib import Path

from measure import HERE, measure, replace
from report import BATCHES, BUDGETS, CASES, MODES, read

BEFORE = "791fba78fe499a06be399dd196887def24014c4f"
REVISIONS = {
    "base": "2200f02257752cb753888ac9db4a3a5fecbf4e0c",
    "before": BEFORE,
    "charge": BEFORE,
    "candidate": "dfc69e1a397647cce69754f4351bf9c010e55172",
}


def prepare_library(name, folder):
    if name == "charge":
        # Diagnostic build only. The probe requires inline completion and
        # never cancels. Without Keep a late handler could lose its charge.
        path = folder / "ServerApplication.cs"
        path.write_text(replace(path.read_text(),
                                "wire.BodyCharge is { } charge ? Keep(charge) : handler", "handler"))


def report(path):
    costs, sizes = read(path, REVISIONS, shared_base=True)
    if len(set(sizes.values())) != 1:
        raise ValueError("Options changed across builds")
    # Both baselines already use the options supplied by the host.
    # Estimate the components from one POST. Check every other combination,
    # including controls that should have no per-request saving.
    def single(build):
        return costs[build, 3, "fixed", 1, "buffered", "default"]

    wrapper = single("before") - single("charge")
    charge = single("charge") - single("candidate")
    print(f"Saved per nonempty buffered request: wrapper {wrapper:g}, charge {charge:g} bytes")
    if min(wrapper, charge) <= 0:
        raise ValueError("Expected both changes to save bytes")
    print("Managed bytes/request for a three-byte fixed POST:", *REVISIONS)
    for (size, framing), batch, mode, budget in product(CASES, BATCHES, MODES, BUDGETS):
        key = size, framing, batch, mode, budget
        count = batch if size and mode == "buffered" else 0
        expected = (0, count * wrapper, count * charge)
        values = [costs[(build, *key)] for build in REVISIONS]
        actual = tuple(a - b for a, b in zip(values, values[1:]))
        if actual != expected:
            raise ValueError(f"{key}: saved {actual}, predicted {expected} bytes per connection")
        if key == (3, "fixed", batch, "buffered", "default"):
            print(f"{batch} per connection:", *(v / batch for v in values))
    print("All median allocation deltas agree.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", type=Path, help="empty directory for fresh builds and lifetime.csv")
    work = parser.parse_args().measure
    if work:
        measure(work, REVISIONS, prepare_library=prepare_library, filename="lifetime.csv")
    report((work or HERE) / "lifetime.csv")
