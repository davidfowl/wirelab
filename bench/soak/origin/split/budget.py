"""Derive split-host clock inputs and compare them with a retained Azure load plan."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from scripts.azure import recovery
from .. import demand, resources, trial
from .host import SETUP_NS

PPB = 10**9
PS_PER_NS = 1000
ERROR_TERMS = ("reference_ps", "resolution_ps", "bracket_ps", "other_ps")


def ceiling(n, d):
    return (n + d - 1) // d


def host(record):
    if not isinstance(record, dict) or set(record) != {"rate_ppb", "evidence_sha256", *ERROR_TERMS}:
        raise ValueError("expected the rate, reading error terms and evidence for each host")
    if not re.fullmatch("[0-9a-f]{64}", record["evidence_sha256"]):
        raise ValueError("expected SHA-256 of the independent clock evidence")
    rate = demand.count(record, "rate_ppb")
    error = sum(demand.count(record, term) for term in ERROR_TERMS)
    if rate >= PPB or not error:
        raise ValueError("expected a rate below one billion ppb and positive reading error")
    return rate, error


def derive(record):
    fields = {"harness", "archive_sha256", "rate", "vm_size", "reference", "origin", "driver"}
    if not isinstance(record, dict) or set(record) not in (fields, fields | {"revision"}):
        raise ValueError("expected one service trial and two reviewed clock budgets")
    if (not re.fullmatch("[0-9a-f]{40}", record["harness"])
            or not re.fullmatch("[0-9a-f]{64}", record["archive_sha256"])
            or record["vm_size"] != "Standard_D4s_v7"
            or demand.count(record, "rate") not in (demand.TARGET // 2, demand.TARGET)):
        raise ValueError("expected the full harness SHA, archive digest, service rate and D4s v7")
    if "revision" in record:
        # Match the explicit load dispatch before buying either VM. A default
        # RC10 dispatch instead writes the controller SHA twice in its receipt.
        revision = record["revision"]
        if not isinstance(revision, str) or revision == record["harness"]:
            raise ValueError("expected a distinct archived revision")
        if recovery.select(revision)[0].digest != record["archive_sha256"]:
            raise ValueError("different archive for the reviewed candidate")
    if not isinstance(record["reference"], str) or not record["reference"].strip():
        raise ValueError("missing common reference")
    a, origin = host(record["origin"])
    b, driver = host(record["driver"])
    # The driver can advance by as little as (PPB - b) / PPB of reference
    # time. Rate.lean proves the bound in both directions for this denominator.
    drift = ceiling(PPB * (a + b), PPB - b)
    error = ceiling(origin + driver, PS_PER_NS)
    if not 0 < drift < PPB or error >= 10**9:
        raise ValueError("clock bounds do not fit the positive nine-digit load inputs")
    # With an instant exchange the full setup lead and run still accrue drift.
    # A slower reply costs x = ceil(roundtrip / 2) ns of opening lead and can
    # save at most x ns of drift since drift < PPB. See calibration.schedule.
    duration = SETUP_NS + demand.PERIODS * resources.WINDOW
    opening = error + ceiling(drift * duration, PPB)
    if opening >= SETUP_NS - resources.LEAD:
        raise ValueError("even an instant exchange leaves too little lead for the opening sample")
    return dict(drift_ppb=drift, error_ns=error, minimum_opening_cost_ns=opening)


def compare(results, record, bounds):
    plan, digest = trial.read_plan(results / "trial/plan.json")
    if (not plan.get("split_driver") or not plan.get("candidate")
            or any(key in plan for key in ("local_resources", "stress", "control_archive"))):
        raise ValueError("expected a separate-host service plan")
    transport = json.loads((results / "transport.json").read_bytes())
    mode, harness, revision, status = (results / "receipt").read_text().split()
    expected_revision = record.get("revision", record["harness"])
    if (mode != "load" or revision != expected_revision or harness != record["harness"]
            or harness != transport["harness"] or not re.fullmatch("[0-9]{1,3}", status)
            or int(status) > 255):
        raise ValueError("different load harness or invalid receipt")
    if plan["rate"] != record["rate"] or plan["candidate"]["archive_sha256"] != record["archive_sha256"]:
        raise ValueError("different service rate or candidate archive")
    if "revision" not in record:
        if plan["candidate"].get("revision") != recovery.RC10:
            raise ValueError("expected a default RC10 load or an explicit candidate revision")
    else:
        target, _, _ = recovery.select(record["revision"])
        if plan["candidate"] != dict(target.record, archive_sha256=target.digest, root="left"):
            raise ValueError("different recorded load application")
        hosts = json.loads((results / "load-hosts.json").read_bytes())
        if hosts != dict(harness=harness, origin=record["vm_size"], driver=record["vm_size"]):
            raise ValueError("different load hosts or harness")
    for key in ("drift_ppb", "error_ns"):
        if plan["clock_exchange"][key] != bounds[key]:
            raise ValueError(f"{key} differs from the reviewed calculation")
    # Report failures as well. Matching arithmetic never changes the run status.
    return dict(plan_sha256=digest, guest_exit=int(status), planned_radius_ns=plan["uncertainty_ns"])


def audit(path, results=None, reviewed_sha256=None):
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    if (results is None) != (reviewed_sha256 is None):
        raise ValueError("supply both the original review digest and the extracted results")
    if reviewed_sha256 is not None and reviewed_sha256 != digest:
        raise ValueError("clock review changed since dispatch")
    record = json.loads(data)
    bounds = derive(record)
    report = dict(review_sha256=digest, harness=record["harness"], rate=record["rate"],
                  scope="arithmetic only", **bounds)
    if "revision" in record:
        report["revision"] = record["revision"]
    if results is not None:
        report.update(compare(results, record, bounds))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--review-sha256")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.review, args.results, args.review_sha256), indent=2))
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as error:
        parser.error(str(error))
