"""Check the RC12 Azure rehearsal from the archived guest results, without a server."""
import argparse
import gzip
import json
from pathlib import Path
import re

from bench.rollout.receipts.replay import require
from bench.soak.origin import limits
from evidence.server_build.b9923a21.rollout import replay
from . import run


def check_machine(machine, harness, report, pair):
    old, new = pair
    # guest.sh records the revisions and sha256sum output. rollout.sh appends
    # the workload and the guest's effective CPU set before starting traffic.
    require(re.fullmatch("[0-9a-f]{40}", harness) and machine[:2] == ["azure-rollout", harness]
            and machine[-7:-5] == [run.RC11, run.RC12]
            and machine[-5].startswith(report["nginx"] + "  ") and machine[-5].endswith("/objs/nginx")
            and machine[-4:-1] == [f"{old.digest}  /srv/wirelab/RC11_ZIP.zip",
                                   f"{new.digest}  /srv/wirelab/RC12_ZIP.zip", "workload=rc12"],
            "different RC12 rollout inputs")
    cpus = limits.cpus(machine[-1])
    require(len(cpus) == limits.CPUS and report["service_cpus"] == sorted(cpus)
            and report["driver_cpu"] is None, "different rollout CPU assignment")


def check(report, traffic, trace, status, folder, harness):
    pair = run.targets()
    check_machine((folder / "machine.txt").read_text().splitlines(), harness, report, pair)
    replay.check_pair(report, traffic, trace, status, pair)


def review(folder, harness):
    # execute.sh writes this outer receipt even if the guest failed.
    require((folder / "receipt").read_text().split() == ["rollout", harness, harness, "0"],
            "wrong or failed rollout receipt")
    status = int((folder / "exit.txt").read_text())
    require(status == 0, "failed observer")
    report = json.loads((folder / "report.json").read_bytes())
    check(report, gzip.decompress((folder / "traffic.json.gz").read_bytes()),
          (folder / "switches.trace").read_text(), status, folder, harness)
    print(sum(w["checked"] for w in report["windows"]), "steady replies checked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("harness", help="reviewed main SHA from the dispatch")
    args = parser.parse_args()
    review(args.folder, args.harness)
