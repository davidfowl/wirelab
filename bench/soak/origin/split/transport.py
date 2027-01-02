"""Report process CPU from an original Azure load archive, independently of the scores."""
import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory

from evidence.server_build import trial as archive
from scripts.azure import pair, watch
from .. import demand, trial

RC10 = "b9923a213f3c5b19a75e137ca252a088fd195573"
WRITER = "65a2276205b3ba8774af704f70c7cc923979a944"
WORKLOAD = {"load-hosts.json", "machine.txt", "transport.json", "trial/plan.json", "ssh.time", "driver.stderr"}
WITNESS = {"witness-ssh.time", "witness.stderr", "witness-exit.json", "witness.jsonl"}


def timing(data, *, remote=False):
    """GNU time -p prints two decimal places on the pinned Ubuntu guests."""
    lines = data.splitlines()
    if remote:
        if (len(lines) < 6 or not lines[0] or lines[1] != b"4"
                or not lines[2].startswith(b"Python 3.")):
            raise ValueError("missing driver machine record")
    elif len(lines) != 3:
        raise ValueError("expected one SSH timing record")
    # Other diagnostic text belongs only in the source archive.
    if any(re.match(rb"^(real|user|sys)\s", line) for line in lines[:-3]):
        raise ValueError("ambiguous timing record")
    counts = {}
    for field, line in zip(("real", "user", "sys"), lines[-3:], strict=True):
        match = re.fullmatch(field.encode() + rb" ([0-9]+)\.([0-9]{2})", line)
        if not match:
            raise ValueError("missing or invalid timing record")
        counts[field + "_cs"] = 100 * int(match[1]) + int(match[2])
    return dict(counts, cpu_cs=counts["user_cs"] + counts["sys_cs"])


def records(path):
    """Read selected members only. Never unpack the guest logs."""
    result = {}
    with tarfile.open(path, "r|gz") as bundle:
        for member in bundle:
            key = member.name.removeprefix("./")
            if key not in WORKLOAD | WITNESS:
                continue
            if key in result or not member.isfile():
                raise ValueError("duplicate or invalid transport input")
            stream = bundle.extractfile(member)
            if key == "witness.jsonl":
                # Keep only the digest and final receipt, regardless of probe count.
                digest = sha256()
                last = b""
                while line := stream.readline(65537):
                    if len(line) > 65536:
                        raise ValueError("invalid witness record")
                    digest.update(line)
                    last = line
                result[key] = digest.hexdigest(), json.loads(last)
            else:
                if member.size > 1 << 20:
                    raise ValueError("oversized transport input")
                result[key] = stream.read()
    if not WORKLOAD <= result.keys():
        raise ValueError("missing transport input")
    return result


def exit_status(record, key):
    # subprocess can report a negative signal number on Linux.
    value = record[key]
    if type(value) is not int or not -64 <= value <= 255:
        raise ValueError("invalid process status")
    return value


def check_revisions(harness, revision):
    if not re.fullmatch("[0-9a-f]{40}", harness):
        raise ValueError("invalid harness revision")
    if revision is not None and (revision == harness or not re.fullmatch("[0-9a-f]{40}", revision)):
        raise ValueError("expected a distinct full candidate revision")


def audit(path, digest, harness, expected, *, revision=None):
    check_revisions(harness, revision)
    if path.stat().st_size > watch.MAX_BYTES:
        raise ValueError("invalid result size")
    with path.open("rb") as source:
        if file_digest(source, "sha256").hexdigest() != digest:
            raise ValueError("different result archive")
    # Earlier writer runs used the main SHA in both receipt fields.
    status = watch.receipt(path, "load", harness, revision or harness)
    data = records(path)
    hosts = json.loads(data["load-hosts.json"])
    size = hosts["origin"]
    if (size not in ("Standard_D4s_v5", "Standard_D4s_v7")
            or hosts != dict(harness=harness, origin=size, driver=size)):
        raise ValueError("different load hosts or harness")
    transport = json.loads(data["transport.json"])
    if (transport["harness"] != harness or transport["driver"] != pair.DRIVER
            or not 1024 <= demand.count(transport, "loopback_port") <= 65535):
        raise ValueError("different driver or harness")
    with TemporaryDirectory() as folder:
        saved = Path(folder) / "plan.json"
        saved.write_bytes(data["trial/plan.json"])
        plan, plan_digest = trial.read_plan(saved)
    trial.check_candidate(plan, expected)
    if (plan.get("split_driver") is not True or plan.get("collect_outcomes") is not True
            or "control_archive" in plan or "local_resources" in plan):
        raise ValueError("expected separate-host candidate trial")
    machine = data["machine.txt"].decode().splitlines()
    if revision is not None:
        # guest.sh records the candidate commit and the digest of the inner
        # load ZIP, separately from the main SHA and results.tgz digest.
        candidate = plan.get("candidate", {})
        pin = candidate.get("archive_sha256")
        revisions = [line for line in machine[2:] if re.fullmatch("[0-9a-f]{40}", line)]
        archives = [line for line in machine if line.endswith("/LOAD_ZIP.zip")]
        if (candidate.get("revision") != revision or not isinstance(pin, str)
                or not re.fullmatch("[0-9a-f]{64}", pin)
                or revisions != [revision] or archives != [f"{pin}  /srv/wirelab/LOAD_ZIP.zip"]):
            raise ValueError("different candidate revision or load ZIP")
    exchange = plan["clock_exchange"]
    schedule = f'rate={plan["rate"]} drift_ppb={exchange["drift_ppb"]} error_ns={exchange["error_ns"]}'
    enabled = bool(data.keys() & WITNESS)
    if (machine[:2] != ["azure-load", harness]
            or [line for line in machine if line.startswith("rate=")] != [schedule]
            or [line for line in machine if line.startswith("load_witness=")] != [f"load_witness={int(enabled)}"]
            or (enabled and not WITNESS <= data.keys())):
        raise ValueError("different load profile or incomplete timing stream")
    report = dict(scope="process times only", result_sha256=digest, harness=harness, vm_size=size,
                  plan_sha256=plan_digest, archive_sha256=plan["candidate"]["archive_sha256"],
                  rate=plan["rate"], stress=plan.get("stress", False), guest_exit=status,
                  host_exit=exit_status(transport, "host_exit"), driver_exit=exit_status(transport, "driver_exit"),
                  forwarding_ssh=timing(data["ssh.time"]), driver=timing(data["driver.stderr"], remote=True))
    report["pair_exit"] = pair.pair_status(report["host_exit"], report["driver_exit"])
    if revision is not None:
        report["revision"] = revision
    if enabled:
        stream_digest, footer = data["witness.jsonl"]
        end = json.loads(data["witness-exit.json"])
        if (stream_digest != end["sha256"] or footer["plan_sha256"] != plan_digest
                or footer["harness"] != harness or exit_status(footer, "pair_exit") != report["pair_exit"]):
            raise ValueError("different timing stream")
        report["witness"] = dict(ssh=timing(data["witness-ssh.time"]),
                                 responder=timing(data["witness.stderr"], remote=True),
                                 observer_cpu_ns=demand.count(footer, "observer_cpu_ns"),
                                 responder_exit=exit_status(end, "responder_exit"))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="original results.tgz")
    parser.add_argument("sha256", help="Result SHA-256 from the collection job")
    parser.add_argument("harness", help="reviewed main commit")
    parser.add_argument("archive", type=Path, help="original load ZIP, default RC10 writer-half-load.zip")
    parser.add_argument("--revision", help="full candidate SHA for a load dispatched with an explicit revision")
    args = parser.parse_args(argv)
    try:
        check_revisions(args.harness, args.revision)
        revision = args.revision or RC10
        candidate = archive.selected(Path("evidence/server_build") / revision[:8], args.archive,
                                     revision, "dotnet", "left", probe_revision=WRITER if revision == RC10 else None)
        report = audit(args.results, args.sha256, args.harness, candidate, revision=args.revision)
    except (KeyError, OSError, ValueError, TypeError, AttributeError, tarfile.TarError):
        parser.error("incomplete or mismatched transport evidence")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
