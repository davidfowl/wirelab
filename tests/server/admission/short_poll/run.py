"""Poll sooner after a single successful idle claim in a disposable listener."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from .. import busy_probe
from ..batch_limit import run as paired
from ..first_claim import run as first

ARMS = ("stock", "short")


def variant(path):
    if path.resolve() == (busy_probe.ROOT / "src/csharp/IdleSlots.cs").resolve():
        raise ValueError("expected a disposable watcher")
    # Keep IntervalMs for the idle floor and all ordinary polls. Consume
    # the shorter delay once, even if the next outer queue check fails.
    busy_probe.instrument(path, [
        ("async Task Watch()\n    {", "async Task Watch()\n    {\n        int delay = IntervalMs;"),
        ("await Task.Delay(TimeSpan.FromMilliseconds(IntervalMs), clock, accepting);",
         "await Task.Delay(TimeSpan.FromMilliseconds(delay), clock, accepting);\n"
         "                delay = IntervalMs;"),
        ("CloseLongestIdle();", "delay = CloseLongestIdle() ? 10 : IntervalMs;"),
        ("void CloseLongestIdle()", "bool CloseLongestIdle()"),
        ("if (since == Slot.Retiring) return;", "if (since == Slot.Retiring) return false;"),
        ("if (eligible == 0 || !HasWaiter()) return;",
         "if (eligible == 0 || !HasWaiter()) return false;"),
        (paired.BUDGET, "int budget = 1;"),
        ("continuation = (oldest[^1], cutoff);",
         "continuation = (oldest[^1], cutoff);\n        return count < budget;"),
    ])


def build(work):
    # Reuse the same-path library rebuild and unchanged observer from #222.
    with patch.object(first, "variant", variant):
        apps, hook = first.build(work)
    return dict(stock=apps["stock"], short=apps["first"]), hook


def extract(root, kind):
    with patch.object(paired, "ARMS", ARMS):
        data = paired.extract(root, kind)
    if kind == "idle":
        for arm in ARMS:
            for row in data[arm]["launches"]:
                path = root / arm / row["name"] / "server.log"
                events = list(paired.busy_timeline.events(path))
                for waiter in row["waiters"]:
                    writes = [e for e in events if e.port == waiter["port"] and e.name == "replied"]
                    if writes and (len(writes) != 1 or writes[0].slot != waiter["slot"]):
                        raise ValueError("ambiguous waiter completion")
                    waiter["replied"] = writes[0].ns if writes else None
    return data


def capture(root, kind, client, server):
    with patch.object(paired, "ARMS", ARMS), patch.object(paired, "build", build):
        paired.capture(root, kind, client, server)
    with (root / "results.json").open("x") as out:
        print(json.dumps(extract(root, kind), separators=(",", ":")), file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("busy", "idle"))
    parser.add_argument("--keep", required=True, type=Path)
    parser.add_argument("--cpus", required=True, nargs=2, type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable response assertions")
    capture(args.keep, args.kind, *args.cpus)
