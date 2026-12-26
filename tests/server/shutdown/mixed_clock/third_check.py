"""Control for the complete third body followed by interrupted 3 (#235)."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .capture import trial
from .probe import build
from .replay import BODY, SECOND, ordered, require
from .stop_results import failed


def verify(row):
    require(failed(row, row["verdict"]["error"]) == "order 3", "expected writer 3 mismatch")
    _, second, third = row["writers"]
    require(third["sent"] == third["cancelled"] == 1 and third["written"] == 0,
            "expected a successful transport and cancelled application write")
    require(row["reads"]["3"]["bytes"] == BODY, "missing delivered bytes")
    require(row["lines"][2][0] == "interrupted 3", "wrong first failure")
    if row["hold"] == "third-check":
        ordered(row["start"], second["printed"], third["transport"], row["start"] + SECOND,
                third["returning"], third["observed"], third["printed"], row["writers"][0]["printing"])
    else:
        require(row["hold"] == "none", "unknown control")


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        app = build(Path(work))
        for _ in range(3):
            row = trial(app, "third-check")
            print(json.dumps(row, separators=(",", ":")), flush=True)
            verify(row)
