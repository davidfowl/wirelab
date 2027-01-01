"""Recheck the 12-minute RC11 rehearsal from its recorded turns, without running a server."""
import gzip
import json
from pathlib import Path
from unittest.mock import patch

from bench.rollout.receipts.replay import require
from evidence.server_build.b9923a21.rollout import replay as rc10
from . import run

HERE = Path(__file__).parent
HOST = ["rollout-rc11", "b3fd5d8bd0aa26a6882c9ee8dc4284be1f190e9b 53175969365 1",
        "b3fd5d8bd0aa26a6882c9ee8dc4284be1f190e9b Linux X64", run.RC10, run.RC11]


def check(report, traffic, trace, status):
    # RC10's checker with this pair: its fallback is RC10 and its candidate is RC11.
    with patch.multiple(rc10.run, targets=run.targets, RC10=run.RC11):
        rc10.check(report, traffic, trace, status, fallback=run.RC10)


def replay(folder=HERE):
    report = json.loads((folder / "report.json").read_bytes())
    machine = (folder / "machine.txt").read_text().splitlines()
    require(machine[:5] == HOST and
            machine[-3:] == [report["nginx"], *[b["archive"] for b in report["builds"]]], "different host inputs")
    check(report, gzip.decompress((folder / "traffic.json.gz").read_bytes()),
          (folder / "switches.trace").read_text(), int((folder / "exit.txt").read_text()))
    print(sum(w["checked"] for w in report["windows"]), "steady replies checked")
    print("upstream attempts by process including probes", report["attempts"])
    print("completed by process including direct probes", [row["Completed"] for row in report["outcomes"]])
    print("recorded traffic misses", report["issues"])
    return report


if __name__ == "__main__":
    replay()
