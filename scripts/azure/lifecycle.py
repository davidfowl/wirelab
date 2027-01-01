"""One disposable WireLab test at a time in an explicitly dedicated Azure group."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
import subprocess
import sys
import time

OWNER = "davidfowl/wirelab"
GROUP = "wirelab-testing"
LEASE = "wirelabLease"
LIFETIME = {mode: hours * 3600 for mode, hours in {
    "verify": 13, "candidate": 8, "benchmark": 8, "qualification": 2,
    "load": 2, "rollout": 2, "recovery": 2,
}.items()}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def az(*args, output="json", private=False):
    # Never log a command line, delegated URL or VM command response.
    proc = subprocess.run(["az", *args, "--only-show-errors", "-o", output],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.returncode:
        reason = "" if private else proc.stderr.strip()[:500]
        raise RuntimeError(f"Azure {' '.join(args[:2])} failed. {reason}")
    if output == "json":
        return json.loads(proc.stdout)
    return proc.stdout.strip()


def group():
    info = az("group", "show", "-n", GROUP)
    require(info["name"] == GROUP and (info.get("tags") or {}).get("wirelabSandbox") == OWNER,
            "Expected the dedicated wirelab-testing group and wirelabSandbox tag")
    return info


def run_id():
    value = f'{os.environ["GITHUB_RUN_ID"]}-{os.environ["GITHUB_RUN_ATTEMPT"]}'
    require(re.fullmatch(r"[1-9][0-9]{0,19}-[1-9][0-9]{0,5}", value), "Invalid Actions run")
    return value


def lease(info):
    raw = info["tags"].get(LEASE)
    if raw is None:
        return None, None
    match = re.fullmatch(r"([1-9][0-9]{0,19}-[1-9][0-9]{0,5})-([0-9]{10})", raw)
    require(match, "Malformed lease. Inspect the group manually.")
    return match[1], int(match[2])


def inventory():
    return az("resource", "list", "-g", GROUP)


def reserve(mode):
    info = group()
    require(lease(info)[0] is None and not inventory(), "Group is in use or contains leftovers")
    owner = run_id()
    expiry = int(time.time()) + LIFETIME[mode]
    az("group", "update", "-n", GROUP, "--set", f"tags.{LEASE}={owner}-{expiry}", output="none")
    require(lease(group()) == (owner, expiry), "Could not confirm the test lease")
    print("Lease", owner, "expires", datetime.fromtimestamp(expiry, timezone.utc).isoformat(), flush=True)
    return owner, expiry


def storage(owner):
    return "wl" + sha256(f"{OWNER}/{owner}".encode()).hexdigest()[:20]


def order(owner):
    # OS disks and auto-shutdown schedules may lack the VM tags.
    # A name match by itself or a tag on an unrelated resource is insufficient.
    prefix = "wl-" + owner
    vms = [prefix + "-origin", prefix + "-driver"]
    result = []
    for kind, names in [
        ("microsoft.devtestlab/schedules", ["shutdown-computevm-" + vm for vm in vms]),
        ("microsoft.compute/virtualmachines", vms),
        ("microsoft.network/networkinterfaces", [vm + "-nic" for vm in vms]),
        ("microsoft.compute/disks", [vm + "-os" for vm in vms]),
        ("microsoft.network/virtualnetworks", [prefix + "-net"]),
        ("microsoft.network/natgateways", [prefix + "-nat"]),
        ("microsoft.network/publicipaddresses", [prefix + "-ip"]),
        ("microsoft.storage/storageaccounts", [storage(owner)]),
    ]:
        result.extend((kind, name) for name in names)
    return result


def cleanup(*, expired_only, now=None):
    info = group()
    owner, expiry = lease(info)
    if owner is None:
        require(not inventory(), "Unexpected resources without a lease. Inspect the group.")
        print("Group is empty.")
        return
    if expired_only:
        if (time.time() if now is None else now) < expiry:
            print("Lease still active.")
            return
    elif owner != run_id():
        print("A different run owns the lease. No changes.")
        return

    # Retry partial provisioning, delayed disk detachment and eventual list consistency.
    allowed = order(owner)
    empty = False
    for attempt in range(12):
        require(lease(group()) == (owner, expiry), "Lease changed during cleanup")
        # Canceling the runner does not stop an ARM deployment. Never release an
        # apparently empty group while this run can still create more resources.
        states = az("deployment", "group", "list", "-g", GROUP, "--query",
                    f"[?name=='wl-{owner}'].properties.provisioningState")
        if any(state not in ("Succeeded", "Failed", "Canceled") for state in states):
            empty = False
            if attempt < 11:
                time.sleep(15)
            continue
        rows = inventory()
        if not rows and empty:
            # Delete only this exact tag pair, preserving a replacement lease.
            az("tag", "update", "--resource-id", info["id"], "--operation", "Delete",
               "--tags", f"{LEASE}={owner}-{expiry}", output="none")
            require(lease(group())[0] is None and not inventory(), "Cleanup not confirmed")
            print("Verified empty resource group after", owner)
            return
        empty = not rows
        vms = {row["name"].lower() for row in rows if row["type"].lower() == "microsoft.compute/virtualmachines"}
        for kind, name in allowed:
            # Preserve independent shutdown until a fresh read confirms VM removal.
            if kind == "microsoft.devtestlab/schedules" and name.removeprefix("shutdown-computevm-") in vms:
                continue
            for row in rows:
                if (row["type"].lower(), row["name"].lower()) != (kind, name):
                    continue
                expected = f'{info["id"]}/providers/{kind}/{name}'.lower()
                require(row["id"].lower() == expected, "Unexpected resource ID")
                print("Removing", name, flush=True)
                try:
                    # The CLI can select a Compute API ahead of a region's rollout.
                    # Match the VM API used by trial.bicep.
                    version = ("--api-version", "2024-11-01") if kind == "microsoft.compute/virtualmachines" else ()
                    az("resource", "delete", "--ids", row["id"], *version, output="none")
                except RuntimeError:
                    print("Will recheck", name)
        if attempt < 11:
            time.sleep(15)
    raise RuntimeError("Cleanup incomplete. Lease retained. Check the dedicated group and rerun cleanup.")


if __name__ == "__main__":
    require(sys.argv[1:] in (["cleanup"], ["sweep"]), "Expected cleanup or sweep")
    cleanup(expired_only=sys.argv[1] == "sweep")
