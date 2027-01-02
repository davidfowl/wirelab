"""Recheck a collected managed RC12 rehearsal from an already verified results directory."""
import argparse
import json
from pathlib import Path
import re

from bench.rollout.receipts.replay import require
from evidence.server_build import edge
from evidence.server_build.d51511ae.rollout import run
from . import queued_switch, receipt, rollout

MODES = ("managed-rc12", "queue-rc12")
HERE = Path(__file__).resolve().parent


def inputs(folder, harness, mode, nginx):
    require(mode in MODES and re.fullmatch("[0-9a-f]{40}", harness), "unexpected service review")
    require((folder / "receipt").read_text().split() == ["rollout", harness, harness, "0"],
            "wrong or failed guest")
    service = folder / "service"
    require((service / "capture.txt").read_text().split() == ["0"]
            and (service / "exit.txt").read_text().split() == ["0", "0"], "capture or cleanup failed")

    old, new = run.targets()
    host = (folder / "machine.txt").read_text().splitlines()
    require(host[:2] == ["azure-rollout", harness] and len(host) >= 10
            and host[-6:-4] == [run.RC11, run.RC12]
            and host[-4].startswith(nginx + "  ") and host[-4].endswith("/objs/nginx")
            and host[-3:] == [f"{old.digest}  /srv/wirelab/RC11_ZIP.zip",
                              f"{new.digest}  /srv/wirelab/RC12_ZIP.zip", f"workload={mode}"],
            "wrong service workload or inputs")

    machine = (service / "machine.txt").read_text().splitlines()
    require(len(machine) == 12 and machine[:2] == [f"{harness} {mode}", "vm_size=Standard_D4s_v7"]
            and machine[2].startswith("systemd ") and machine[3] == host[2]
            and machine[4].startswith("Microsoft.AspNetCore.App 11.0.1 [")
            and machine[5].startswith("Microsoft.NETCore.App 11.0.1 [")
            and machine[6:] == [new.digest, edge.fingerprint(HERE / "service.py"),
                                edge.fingerprint(HERE / "wirelab-origin@.service"),
                                "nsenter cgroup-v2 matched", old.digest, nginx],
            "wrong service machine or installation")
    for port, target in zip(receipt.GENERATIONS, (old, new, old), strict=True):
        manifest = (service / f"{port}.sha256").read_text().splitlines()
        expected = [f"{digest}  ./{Path(name).name}" for name, digest in target.record["files"].items()]
        require(sorted(manifest) == sorted(expected), f"wrong files on {port}")


def check(folder, harness, mode):
    service = folder / "service"
    queue = mode == "queue-rc12"
    report = json.loads((service / ("queue.json" if queue else "report.json")).read_bytes())
    inputs(folder, harness, mode, report["nginx"])
    if queue:
        trace = queued_switch.check(report, rc12=True)
        recorded = service / "queue.trace"
    else:
        trace = rollout.review(service, rc12=True)
        recorded = service / "service.trace"
    require(trace == recorded.read_text(), "different service trace")
    print(f"{mode} receipts and replay agree. Check Vigil and Azure teardown separately.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("harness", help="reviewed main commit from dispatch")
    parser.add_argument("workload", choices=MODES)
    args = parser.parse_args()
    check(args.folder, args.harness, args.workload)
