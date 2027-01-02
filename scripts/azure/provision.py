"""Provision a private, temporary test network and start one detached guest run."""
import csv
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from . import recovery
from .lifecycle import LIFETIME, az, GROUP, group, lease, OWNER, require, reserve, storage

BASE = Path("evidence/server_build")
RC12_SERVICES = ("managed-rc12", "queue-rc12")
RC12_ROLLOUTS = ("rc12", *RC12_SERVICES)
ARCHIVES = {
    "RC10_ZIP": (BASE / "b9923a21/resources/archives.csv", "writer-half-load.zip"),
    "RC9_ZIP": (BASE / "5fcf11ef/archives.csv", "load-dotnet.zip"),
}
CONTAINER = "trial"
RESULT = "results.tgz"


def plan(env):
    mode = env["MODE"]
    require(mode in LIFETIME, "Invalid test")
    harness = env["GITHUB_SHA"]
    revision = env.get("REVISION") or harness
    for value in (harness, revision):
        require(re.fullmatch("[0-9a-f]{40}", value), "Expected a full Git commit")
    if mode in ("recovery", "candidate"):
        require(env.get("REVISION"), "Choose a recorded revision or candidate commit")
    elif mode == "load" and env.get("REVISION"):
        # Explicit selection always requires a reviewed archive. A missing
        # revision retains the original RC10 writer trial.
        require(revision != harness, "Select a candidate with prior archive records")
        recovery.inputs(revision)
    elif mode != "verify":
        require(revision == harness, "This mode uses the harness revision")
    args = dict(MODE=mode, REVISION=revision, HARNESS=harness)
    workload = env.get("WORKLOAD") or "default"
    if workload.startswith("soak-"):
        workload, _, hours = workload.rpartition("-")
        require(mode == "benchmark" and workload.startswith("soak-") and hours in ("1h", "4h", "5h"),
                "Choose a benchmark soak and duration")
        args["HOURS"] = hours[0]
    choices = {
        "benchmark": ("compare", "sendfile", "profile", "collect", "nightly-csharp", "nightly-blood",
                      "soak-csharp", "soak-aot", "soak-blood", "soak-rattle", "soak-kestrel", "soak-go"),
        "recovery": ("half", "mixed", "waiter", "recovery"),
        "rollout": ("default", "rc11", *RC12_ROLLOUTS, "supervised", "download", "backlog", "nginx",
                    "units", "managed", "queue"),
    }
    require(workload in choices.get(mode, ("default",)), "Choose a workload for this mode")
    if workload != "default":
        args["WORKLOAD"] = workload
    if workload in RC12_SERVICES:
        require(env.get("REVIEWED_SHA"), "The RC12 service review requires a pinned Dsv7 controller")
    if env.get("REVIEWED_SHA"):
        require(env["REVIEWED_SHA"] == harness, "Dispatch changed from the reviewed main SHA")
        require(env.get("WIRELAB_VM_GENERATION") == "v7", "Reviewed batch requires Dsv7")
    if env.get("LOAD_WITNESS_SHA"):
        require(mode == "load" and env["LOAD_WITNESS_SHA"] == harness,
                "Timing diagnostics require the reviewed main SHA and load mode")
        require(env.get("WIRELAB_VM_GENERATION") == "v7", "Timing diagnostics require D4s v7")
        args["LOAD_WITNESS"] = "1"
    if env.get("ROLLOUT_RSS_SHA"):
        require(mode == "rollout" and workload == "default" and env["ROLLOUT_RSS_SHA"] == harness,
                "RSS diagnostics require the reviewed main SHA and rollout mode")
        require(env.get("WIRELAB_VM_GENERATION") == "v7", "RSS diagnostics require D4s v7")
        args["RSS_ROLLUP"] = "1"
    if mode == "load":
        require(env["RATE"] in ("100", "200", "400"), "Unexpected load tier")
        for name in ("DRIFT_PPB", "ERROR_NS"):
            require(re.fullmatch("[1-9][0-9]{0,8}", env[name]), "Supply independent positive clock bounds")
        args.update({k: env[k] for k in ("RATE", "DRIFT_PPB", "ERROR_NS")})
    return args


def inputs(mode, revision=None, workload=None):
    if mode == "recovery" or (mode == "load" and revision is not None):
        return recovery.inputs(revision)
    if mode == "verify" and revision == recovery.RC10:
        return {"RC10_ZIP": recovery.inputs(revision)["LOAD_ZIP"]}
    if mode not in ("load", "rollout"):
        return {}
    archives = ARCHIVES
    if mode == "rollout" and workload == "rc11":
        archives = {
            "RC10_ZIP": (BASE / "b9923a21/archives.csv", "load-dotnet.zip"),
            "RC11_ZIP": (BASE / "d994cb7c/archives.csv", "load-dotnet.zip"),
        }
    elif mode == "rollout" and workload in RC12_ROLLOUTS:
        archives = {
            "RC11_ZIP": (BASE / "d994cb7c/archives.csv", "load-dotnet.zip"),
            "RC12_ZIP": (BASE / "d51511ae/archives.csv", "load-dotnet.zip"),
        }
    assets = {}
    for key, (index, name) in archives.items():
        if key == "RC9_ZIP" and mode != "rollout":
            continue
        with index.open() as file:
            row, = [item for item in csv.DictReader(file) if item["name"] == name]
        require(row["artifact"].isdigit() and re.fullmatch("[0-9a-f]{64}", row["sha256"]), "Invalid ZIP record")
        assets[key] = row
    return assets


def archives(settings):
    revision = settings["REVISION"]
    if settings["MODE"] == "load" and revision == settings["HARNESS"]:
        revision = None
    return inputs(settings["MODE"], revision, settings.get("WORKLOAD"))


def prepare(settings, folder):
    subprocess.run(["git", "merge-base", "--is-ancestor", settings["REVISION"], settings["HARNESS"]], check=True)
    if settings["MODE"] == "verify":
        script = subprocess.check_output(["git", "show", settings["REVISION"] + ":verify.sh"])
        print("Native script SHA-256", sha256(script).hexdigest())
        print("Guest script SHA-256", sha256(Path("scripts/azure/verify.sh").read_bytes()).hexdigest())
        print("C17 check SHA-256", sha256(Path("scripts/azure/c17.sh").read_bytes()).hexdigest())
    for key, row in archives(settings).items():
        path = folder / key
        with path.open("xb") as file:
            subprocess.run(["gh", "api", f'repos/{OWNER}/actions/artifacts/{row["artifact"]}/zip'],
                           stdout=file, stderr=subprocess.DEVNULL, check=True)
        if key == "LOAD_ZIP" and row.get("container_sha256"):
            recovery.unpack(path, row, settings["REVISION"])
        require(path.stat().st_size == int(row["bytes"]) and sha256(path.read_bytes()).hexdigest() == row["sha256"],
                "Archive differs from reviewed evidence")


def blob_url(account, name, permissions, until):
    expiry = datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    url = az("storage", "blob", "generate-sas", "--as-user", "--auth-mode", "login",
             "--account-name", account, "--container-name", CONTAINER, "--name", name,
             "--permissions", permissions, "--https-only", "--expiry", expiry, "--full-uri",
             output="tsv", private=True)
    require(url.startswith(f"https://{account}.blob.core.windows.net/{CONTAINER}/{name}?")
            and "sig=" in url and "\n" not in url, "Unexpected storage URL")
    return url


def deploy(owner, expiry, mode, generation, public_key):
    # Only public deployment inputs belong in ARM history. Delegate blobs later.
    shutdown = datetime.fromtimestamp(expiry, timezone.utc).strftime("%H%M")
    az("deployment", "group", "create", "-g", GROUP, "-n", "wl-" + owner,
       "--mode", "Incremental", "--template-file", str(Path(__file__).with_name("trial.bicep")),
       "--parameters", f"prefix=wl-{owner}", f"storageName={storage(owner)}",
       f"containerName={CONTAINER}", f"mode={mode}", f"generation={generation}",
       f"shutdownUtc={shutdown}", f"publicKey={public_key}", output="none")


def invoke(vm, script):
    # Run Command can return success on a guest failure. Accept only our terminal marker.
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "command.sh"
        path.write_text("#!/bin/sh\nset -eu\n" + script + '\necho WIRELAB_OK\n')
        data = az("vm", "run-command", "invoke", "-g", GROUP, "--name", vm, "--command-id", "RunShellScript",
                  "--scripts", "@" + str(path), private=True)
    message, = [row["message"] for row in data["value"]
                if row["code"] in ("ComponentStatus/StdOut/succeeded", "ProvisioningState/succeeded")]
    message = message.partition("[stderr]")[0].rstrip()
    require(message.splitlines()[-1:] == ["WIRELAB_OK"], f"Guest preparation failed on {vm}")
    return message


def public_key(message):
    match, = re.findall(r"^ssh-ed25519 [A-Za-z0-9+/=]+(?= |$)", message, re.MULTILINE)
    return match


def checkout(sha):
    return f"""
cloud-init status --wait >/dev/null
export DEBIAN_FRONTEND=noninteractive
apt-get -qq update >/dev/null
apt-get -o DPkg::Lock::Timeout=300 -qq install -y git curl time python3 >/dev/null
mkdir -p /srv/wirelab
cd /srv/wirelab
git clone -q --single-branch --branch main https://github.com/{OWNER}.git repo
cd repo
git checkout -q --detach {sha}
test "$(git rev-parse HEAD)" = {sha}
"""


def load_hosts(prefix, generation, roles=("origin", "driver")):
    # Record Azure's observed sizes separately for each role before guest setup.
    hosts = {}
    for role in roles:
        size = az("vm", "show", "-g", GROUP, "--name", prefix + "-" + role,
                  "--query", "hardwareProfile.vmSize", private=True)
        require(size == "Standard_D4s_" + generation, f"Unexpected load {role} VM size")
        hosts[role.upper() + "_SIZE"] = size
    return hosts


def pair(origin, driver, sha):
    key = public_key(invoke(origin, """
install -d -m 700 /root/.ssh
ssh-keygen -q -t ed25519 -N '' -f /root/.ssh/driver
cat /root/.ssh/driver.pub
"""))
    host = public_key(invoke(driver, checkout(sha) + f"""
chown -R wirelab:wirelab /srv/wirelab/repo
echo '{key}' >> /home/wirelab/.ssh/authorized_keys
cat /etc/ssh/ssh_host_ed25519_key.pub
"""))
    invoke(origin, f"""
echo '10.73.0.5 {host}' > /root/.ssh/known_hosts
ssh -o StrictHostKeyChecking=yes -o BatchMode=yes -i /root/.ssh/driver wirelab@10.73.0.5 true
""")


def launch(settings, folder):
    mode = settings["MODE"]
    generation = os.environ.get("WIRELAB_VM_GENERATION") or "v5"
    require(generation in ("v5", "v7"), "Unsupported Dsv generation")
    with TemporaryDirectory() as tmp:
        key = Path(tmp) / "bootstrap"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
        bootstrap = public_key(key.with_suffix(".pub").read_text())
    owner, expiry = reserve(mode)
    prefix, account = "wl-" + owner, storage(owner)
    deploy(owner, expiry, mode, generation, bootstrap)
    require(lease(group()) == (owner, expiry), "Lease changed during deployment")
    if mode == "load":
        settings.update(load_hosts(prefix, generation))
    elif mode == "rollout" and settings.get("WORKLOAD") in RC12_SERVICES:
        settings.update(load_hosts(prefix, generation, ("origin",)))
    auth = ["--account-name", account, "--auth-mode", "login"]
    for attempt in range(12):
        try:
            az("storage", "container", "show", *auth, "--name", CONTAINER, output="none")
            break
        except RuntimeError:
            if attempt == 11:
                raise
            time.sleep(10)
    for key, row in archives(settings).items():
        path = folder / key
        require(sha256(path.read_bytes()).hexdigest() == row["sha256"], "Changed input")
        az("storage", "blob", "upload", *auth, "--container-name", CONTAINER, "--name", key,
           "--file", str(path), output="none")
    origin = prefix + "-origin"
    if mode == "load":
        pair(origin, prefix + "-driver", settings["HARNESS"])
    invoke(origin, checkout(settings["HARNESS"]))
    require(lease(group()) == (owner, expiry) and expiry - time.time() > 1800, "Lease changed or too short")
    # No identity or Azure account credentials on either VM. Delegate individual blobs.
    lines = ["umask 077", "cd /srv/wirelab/repo"]
    for key, row in archives(settings).items():
        url = blob_url(account, key, "r", time.time() + 900)
        path = "/srv/wirelab/" + key + ".zip"
        lines.append(f"curl --fail --silent --retry 3 {shlex.quote(url)} -o {path}")
        lines.append(f"echo '{row['sha256']}  {path}' | sha256sum --check --status")
        settings[key] = path
    output = blob_url(account, RESULT, "cw", expiry)
    lines.append(f"echo {shlex.quote(output)} > /srv/wirelab/upload-url")
    command = ["systemd-run", "--unit=wirelab", "--working-directory=/srv/wirelab/repo",
               *[f"--setenv={k}={v}" for k, v in settings.items()],
               "/bin/bash", "scripts/azure/execute.sh", str(expiry)]
    lines.append(shlex.join(command))
    invoke(origin, "\n".join(lines))


if __name__ == "__main__":
    settings = plan(os.environ)
    folder = Path(os.environ["RUNNER_TEMP"])
    if sys.argv[1:] == ["prepare"]:
        prepare(settings, folder)
        print("Validated", settings, "and", len(archives(settings)), "archived inputs")
    elif sys.argv[1:] == ["launch"]:
        launch(settings, folder)
    else:
        raise SystemExit("Expected prepare or launch")
