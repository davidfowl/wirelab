"""Compare the original retirement budget with one claim on first pressure."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch

from tests.server.admission.batch_limit import run as paired
from tests.server.admission import busy_probe

ARMS = ("stock", "first")


def variant(path):
    # The state belongs to one watcher. An empty scan or a pending
    # retirement cannot expand the budget. |= must still call the scan
    # when the flag is true.
    busy_probe.instrument(path, [
        ("async Task Watch()\n    {", "async Task Watch()\n    {\n        bool expanded = false;"),
        ("CloseLongestIdle();", "expanded |= CloseLongestIdle(expanded);"),
        ("else continuation = null;", "else { continuation = null; expanded = false; }"),
        ("void CloseLongestIdle()", "bool CloseLongestIdle(bool expanded)"),
        ("if (since == Slot.Retiring) return;", "if (since == Slot.Retiring) return false;"),
        ("if (eligible == 0 || !HasWaiter()) return;",
         "if (eligible == 0 || !HasWaiter()) return false;"),
        (paired.BUDGET, "int budget = expanded ? Math.Clamp(eligible / 8, 1, MaxBatch) : 1;"),
        ("continuation = (oldest[^1], cutoff);",
         "continuation = (oldest[^1], cutoff);\n        return count < budget;"),
    ])


def build(work):
    hook = paired.monitor.build(work)
    stock = busy_probe.build(work)
    first = shutil.copytree(stock.parent, work / "first") / stock.name
    library = work / "src/csharp"
    variant(library / "IdleSlots.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-v:q"], cwd=library / "Http11",
                   check=True, timeout=300)
    binary = library / "Http11/bin/Release/net11.0/Http11.dll"
    if paired.digest(binary) == paired.digest(stock.with_name(binary.name)):
        raise ValueError("expected a different watcher build")
    shutil.copy(binary, first.with_name(binary.name))
    return {"stock": stock, "first": first}, hook


def extract(root, kind):
    with patch.object(paired, "ARMS", ARMS):
        return paired.extract(root, kind)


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
