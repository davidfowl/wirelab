"""Reproduce the incomplete 100/s observation, without granting release credit."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

from bench.soak.origin import attempts, continuous, demand, recovery, replay, resources, trial
from bench.soak.origin.split import proxy, queueing, receipt
from evidence.server_build.d51511ae.rollout.run import RC12
from scripts.azure.recovery import select

HALF = Path(__file__).with_name("half")
CONTROLLER = "7745e3c33a9811511832918b616466c4e19dc573"


def check():
    plan, digest = trial.read_plan(HALF / "plan.json")
    target, _, nginx = select(RC12)
    machine = (HALF / "machine.txt").read_text().splitlines()
    if ((HALF / "receipt").read_text().split() != ["recovery", CONTROLLER, RC12, "1"]
            or (HALF / "exit.txt").read_text().strip() != "2"
            or machine[:2] != ["azure-recovery", CONTROLLER] or machine[-6:-4] != ["workload=half", RC12]
            or [line.split()[0] for line in machine[-4:-1]] != [nginx, target.digest, plan["counter_sha256"]]
            or plan["candidate"] != dict(target.record, archive_sha256=target.digest, root="left")
            or plan["nginx"] != nginx or plan["rate"] != 100 or plan.get("local_resources") is not True):
        raise ValueError("different guest or workload")

    # The live observer flushes each sample before validating it. Replay the
    # exact prefix including the last raw pair, without filling in the tail.
    raw = (HALF / "samples.jsonl").read_bytes()
    if sha256(raw).hexdigest() != "44b390049b1506328ac4e9edb3ce79ed1390617c8f640fc4d497fe2efe23f5fe":
        raise ValueError("different sample file")
    header, *rows = map(json.loads, raw.splitlines())
    if header["plan_sha256"] != digest or len(rows) != 11:
        raise ValueError("different observation")
    for i, row in enumerate(rows[:-1]):
        resources.validate(row, rows[i - 1] if i else None)
    earlier, later = rows[-2:]
    if resources.hwm_drop(later, earlier) != 16:
        raise ValueError("different counter change")
    try:
        resources.validate(later, earlier)
    except ValueError as exc:
        if str(exc) != "lifetime counter decreased":
            raise
        print(f"Rejected reading {len(rows)}: {exc}, {earlier['hwm_kib']} to {later['hwm_kib']} KiB")
    else:
        raise ValueError("observer accepted the decrease")

    data = gzip.decompress((HALF / "traffic.jsonl.gz").read_bytes())
    if sha256(data).hexdigest() != "48ed64459e58284b0de55ff791f8db25023ac0246a180b5d3b16cd241708f84e":
        raise ValueError("different traffic file")
    batch, summary = map(json.loads, data.splitlines())
    opening = summary["opening"]
    if (any(row["plan_sha256"] != digest for row in (batch, summary))
            or opening["sample"] != resources.opening(header, rows[0], rows[1])
            or batch["origin_identity"] != summary["origin_identity"] or summary["drained"] is not False
            or "after" in summary["application"] or "outcomes" in summary):
        raise ValueError("different traffic or missing failure")
    offers = batch["offers"]
    receipt.check(plan, opening)
    receipt.check_tail(offers, summary["recovery"], opening)
    replay.check(offers, start_ns=plan["driver_start_ns"])
    counts = attempts.check_log(summary["attempt_log"], summary["origin_port"], offers)
    windows = list(continuous.windows(offers))
    if (len(windows) != demand.PERIODS or any(demand.check_period(w, 100) for w in windows)
            or max(w["slowest_get_ns"] for w in windows) > continuous.SLOWEST * replay.SECOND
            or recovery.check(summary["recovery"], offers)):
        raise ValueError("traffic or recovery miss")
    print(counts, "worst window p99 (ms)", max(w["due_to_check_p99_ns"] for w in windows) / 1e6)
    print("Queues", queueing.score(summary["application"]["samples"], rows[0]["listener"]))
    print("Proxy", proxy.score(plan, summary))
    print("Resource result incomplete. No allocation verdict.")


if __name__ == "__main__":
    check()
