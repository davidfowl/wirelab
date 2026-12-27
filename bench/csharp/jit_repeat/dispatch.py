"""Hold an independent handler using the same Watch-only assembly as the store."""
import json
from pathlib import Path
import sys

from bench.csharp.dispatch import measure
from bench.csharp.early_tier.run import ARMS, digest, pins
from bench.scale.kestrel.dated.report import require


def validate(row, arm, ids):
    require(row["arm"] == arm and row["ids"] == ids, "dispatch identity")
    hold = row["hold"]
    require((hold["runtime"], hold["phase"], hold["wait"]) == ("single", "handler", "sync")
            and hold["probes"] == hold["complete"] == 8 and hold["pending"] == 0
            and hold["window_ms"] == 2000 and hold["observed_ms"] >= 2000, "callback")


def run(root):
    ids = pins(root)
    for arm in ARMS:
        probe = root / arm / "check"
        require(digest(probe / "Http11.dll") == ids[arm], "dispatch copy")
        hold = measure(probe / "Inspect.dll", "single", "handler", "sync", 8, 2000)
        row = dict(arm=arm, ids=ids, hold=hold)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        validate(row, arm, pins(root))


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
