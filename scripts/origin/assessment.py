"""Retrospective #535 decision for two failed managed handoffs. Never used by capture."""
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from bench.rollout.receipts.replay import require
from bench.soak import run as soak
from bench.soak.origin import CONNECTIONS, resources
from bench.soak.origin.replay import integer
from evidence.server_build.b9923a21.rollout import replay, run, samples
from . import queued_switch, receipt, rollout

# Linux documents VmHWM as inaccurate. This is a local decision about
# observation noise, not a bound on how far the estimate can be wrong.
DROP_KIB = 4
ARCHIVES = {
    "533dbe1be7860acc857f3debc46dfcadeddd1def609324a2d6e82f732d583b26":
        ("07b51e474f6f96de86dc60c1a216918252d8c8cf", "53196152699", "report.json"),
    "e8c9ee9b67e1279805b3c0b37ab05bfba01005f755d1ccc6c49c77c02afe8f12":
        ("7290f4dc967f9128a0ee5e8059458bed877e9dd1", "53197259590", "queue.json"),
}


def check_lifetime(ready, rows):
    """Check the readiness sample and both reads at every milestone in capture order."""
    require(rows, "missing rollout samples")
    previous = None
    decrease = 0
    last_end = 0
    parent_peak = 0

    def observe(row):
        nonlocal previous, decrease
        drop = resources.hwm_drop(row, previous)
        if drop:
            require(not decrease and drop <= DROP_KIB, "VmHWM reporting tolerance exceeded")
            decrease = drop
        require(row["peak_bytes"] <= resources.PEAK_BYTES and row["hwm_kib"] <= soak.PLAN_KIB["C#"](0),
                "rollout memory ceiling exceeded")
        previous = row

    def unit(record):
        nonlocal parent_peak
        observe(record["origin"])
        peak = integer(record["parent"]["peak_bytes"])
        require(parent_peak <= peak <= resources.PEAK_BYTES, "service peak decreased or exceeded budget")
        parent_peak = peak

    unit(ready)
    for row in rows:
        # Retain the original per-sample descriptor, time and resource checks.
        samples.validate([row])
        require(row["began_ns"] >= last_end, "overlapping samples")
        require(row["sockets"] <= rows[0]["sockets"] + CONNECTIONS, "socket budget exceeded")
        last_end = row["ended_ns"]
        observe(row)
        unit(row["service"])
    return decrease


def check_inputs(archive, source, job):
    machine = archive.read("machine.txt").decode().splitlines()
    require(machine[0] == f"{source} {job} 1", "wrong capture")
    require(archive.read("exit.txt") == b"1 0\n" and archive.read("capture.txt") == b"1\n",
            "expected a failed exercise and successful cleanup")
    targets = run.targets(run.RC9)
    require((machine[-2], machine[5]) == tuple(t.digest for t in targets), "different input ZIPs")
    for index, port in enumerate(receipt.GENERATIONS):
        lines = archive.read(f"{port}.sha256").decode().splitlines()
        files = targets[index % 2].record["files"]
        require(len(lines) == len(files) and {s.split()[1]: s.split()[0] for s in lines}
                == {"./" + Path(name).name: digest for name, digest in files.items()}, "different origin files")
    return machine[-1]


def assess(data):
    digest = sha256(data).hexdigest()
    require(digest in ARCHIVES, "not a reviewed ZIP")
    source, job, name = ARCHIVES[digest]
    with ZipFile(BytesIO(data)) as archive:
        nginx = check_inputs(archive, source, job)
        report = json.loads(archive.read(name))
        require(report.get("failure") == "ValueError" and report["nginx"] == nginx, "different result")
        if name == "queue.json":
            groups = queued_switch.measurement_groups(report)
            trace = queued_switch.trace(report["switches"][-1])
        else:
            run.schedule(report)
            groups = run.measurement_groups(report)
            raw = gzip.decompress(archive.read("traffic.json.gz"))
            require(not report["issues"] and json.loads(raw)["ports"] == list(receipt.GENERATIONS),
                    "traffic or route failure")
            replay.check_payload(report, raw, archive.read("switches.trace").decode(), run.RC9)
            rollout.check_units(report)
            trace = rollout.handoff(report)

    drops = []
    rejected = False
    for unit, rows in zip(report["units"], groups, strict=True):
        try:
            samples.validate(rows)
        except ValueError as error:
            if str(error) != "lifetime counter decreased":
                raise
            rejected = True
        drops.append(check_lifetime(unit, rows))
    require(rejected and any(drops), "strict rejection did not reproduce")
    print(f"{job}: strict FAIL, cleanup OK, VmHWM declines (KiB) {drops}, within #535 tolerance",
          file=sys.stderr)
    return trace


if __name__ == "__main__":
    print(assess(Path(sys.argv[1]).read_bytes()), end="")
