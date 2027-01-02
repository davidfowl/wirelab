"""Import only numeric evidence from the two known main-branch jobs."""
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import zipfile
import zlib

from ..nightly import BASE_FIELDS, FIELDS, PERIODS
from ..run import BUDGET, GROWTH, PLAN_KIB, SLOWEST, STEADY, staying

REPO = "davidfowl/wirelab"
LANES = {"csharp": "C#", "blood": "Blood"}
WORKFLOW = "nightly-soak.yml"
TRAFFIC = "Run 20 mixed periods and check recovery"
# Recheck the schema, budgets, adapters and toolchain labels before changing this.
# The ae4a597 driver checks all quiet readings and requires a clean exit.
# #391: both adapters now require Drained before reporting stopped.
# #397: every steady client must progress even without resource columns.
# #417: the Blood adapter now grants its library file access. Traffic is unchanged.
# #433: C#'s extra pool threads fail only if they stay for three periods.
# #465: same workload and budgets, including the pre-settle RSS reading.
# Nightly evidence now keeps process clocks and steady-client progress.
# #483: nightly still passes three arguments and keeps Blood’s 512 connection slots.
# #488: nightly keeps its relative duration and the same 41 lane deadlines.
# #489: only the short leak check delays RSS scoring. Nightly still scores all 20 periods.
# #10: nightly still uses three arguments. Neither host enables outcome counters.
# #506: include the shared argument builder. Nightly retains its three arguments and CSV.
# #436: the Blood host opts into aborting partial replies. Traffic, schema and limits are unchanged.
# #4: C# reuses its download writer. Same bytes, 16 KiB segments, limits and CSV.
# #436: the reset moved into listen_gracefully. The Blood host calls that name with the same arguments.
# #536: Hosted import retired. Continue checking the active short soak inputs in fast CI.
# #537: Additional rollout choices and preflight tests. Same nightly workload and limits.
# #538: collect and detailed comparisons leave the nightly route, CSV and budgets unchanged.
# #10: RC12 adds a rollout choice after the benchmark guest exits. Same nightly inputs.
# #10: RC12 service and queue choices reuse the rollout pair after the nightly dispatch.
REVIEWED = "3642cb5173808908c4bc1f0c71a0d18dbfaaa5c7fd459631077fa56f71f7977a"
PROFILE_FILES = (".github/workflows/azure-tests.yml", "scripts/azure/benchmark.sh",
                 "scripts/azure/guest.sh", "scripts/azure/tools.sh", "bench/library.py", "bench/soak/run.py",
                 "bench/soak/nightly.py", "bench/soak/blood", "bench/soak/csharp",
                 "scripts/setup-dotnet.sh", "bench/soak/origin/__init__.py")


def profile(sha):
    files = subprocess.check_output(["git", "ls-tree", sha, "--", *PROFILE_FILES])
    return hashlib.sha256(files).hexdigest()


def samples(server, archive, digest):
    if hashlib.sha256(archive).hexdigest() != digest:
        raise ValueError("archive digest mismatch")
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        if z.namelist() != ["periods.csv"] or z.infolist()[0].file_size > 32768:
            raise ValueError("unexpected archive")
        reader = csv.reader(io.StringIO(z.read("periods.csv").decode("ascii")), strict=True)
        fields = tuple(next(reader, ()))
        if fields not in (BASE_FIELDS, FIELDS):
            raise ValueError("unexpected columns")
        rows = []
        for cells in reader:
            if len(cells) != len(fields) or cells[0] != server or len(rows) >= PERIODS:
                raise ValueError("unexpected lane or row")
            row = {}
            for key, value in zip(fields[1:], cells[1:]):
                latency = key.endswith("_ms")
                if not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?" if latency else r"[0-9]{1,16}", value):
                    raise ValueError("invalid number")
                row[key] = float(value) if latency else int(value)
            if row["period"] != len(rows) or not row["p50_ms"] <= row["p99_ms"] <= row["slowest_ms"]:
                raise ValueError("unexpected order")
            rows.append(row)
    return rows


def measure(server, rows):
    """Replay the CSV-visible limits. Only the job sees shutdown, unrounded times and individual sockets."""
    first = rows[0]
    half = PERIODS // 2
    before = max(r["quiet_kib"] for r in rows[:half])
    after = max(r["quiet_kib"] for r in rows[half:])
    ceiling = PLAN_KIB[server](first["empty_kib"])
    if not before or any(r["ceiling_kib"] != ceiling or r["empty_kib"] != first["empty_kib"] for r in rows):
        raise ValueError("inconsistent memory baseline")
    for row in rows:
        if not all(row[k] for k in ("active_ns", "server_cpu_ns", "client_cpu_ns", "before_settle_kib")):
            raise ValueError("missing resource reading")
        low, high = row["steady_min"], row["steady_max"]
        if low > high or high + max(0, row["steady_count"] - 1) * low > row["served"]:
            raise ValueError("inconsistent steady client replies")
    metrics = dict(
        active_ns=sum(r["active_ns"] for r in rows),
        server_cpu_ns=sum(r["server_cpu_ns"] for r in rows),
        client_cpu_ns=sum(r["client_cpu_ns"] for r in rows),
        steady_min=min(r["steady_min"] for r in rows) if all(r["steady_count"] == STEADY for r in rows) else None,
        served=sum(r["served"] for r in rows),
        errors=sum(r["errors"] for r in rows),
        p99=max(r["p99_ms"] for r in rows),
        slowest=max(r["slowest_ms"] for r in rows),
        peak=max(max(r["peak_kib"], r["quiet_kib"], r["before_settle_kib"]) for r in rows) / 1024,
        ceiling=ceiling / 1024,
        growth=round((after / before - 1) * 100, 4),
    )
    metrics["rate"] = round(metrics["served"] / (PERIODS * 30), 2)
    checks = {
        "steady client progress": not metrics["steady_min"],
        "traffic errors": metrics["errors"] > 0,
        "slow GET": metrics["slowest"] > SLOWEST * 1000,
        "peak RSS": metrics["peak"] > metrics["ceiling"],
        "quiet RSS": after > before * GROWTH,
        "request budget": any(r["free"] != BUDGET for r in rows),
        "sockets": any(r["sockets"] > first["sockets"] for r in rows),
        "threads": any(staying(server, rows[:end], first["threads"]) for end in range(1, len(rows) + 1)),
    }
    return metrics, [name for name, missed in checks.items() if missed]


def lane(key, job, artifact, compatible, download):
    server = LANES[key]
    traffic = next((s["conclusion"] for s in job.get("steps", []) if s["name"] == TRAFFIC), None)
    data = dict(job=job.get("id"), conclusion=job.get("conclusion"), traffic=traffic,
                status="incomplete", metrics=None, rows=[], reasons=[])
    if not artifact or artifact["expired"]:
        data["reasons"].append("missing or expired CSV")
        return data
    digest = artifact.get("digest") or ""
    if not re.fullmatch("sha256:[a-f0-9]{64}", digest) or artifact["size_in_bytes"] > 65536:
        data["reasons"].append("invalid artifact metadata")
        return data
    data.update(artifact=artifact["id"], digest=digest)
    try:
        data["rows"] = samples(server, download(artifact["id"]), digest[7:])
        if len(data["rows"]) != PERIODS:
            data["reasons"].append("partial CSV")
        elif not compatible:
            data["reasons"].append("profile needs review")
        else:
            if "steady_count" not in data["rows"][0]:
                raise ValueError("missing nightly resource columns")
            data["metrics"], data["reasons"] = measure(server, data["rows"])
            if data["reasons"] or traffic == "failure":
                data["status"] = "fail"
                if not data["reasons"]:
                    data["reasons"].append("traffic job failed")
            elif traffic == data["conclusion"] == "success":
                data["status"] = "pass"
            else:
                data["reasons"].append("job did not succeed")
    except (ValueError, csv.Error, zipfile.BadZipFile, EOFError, RuntimeError, zlib.error):
        data["reasons"].append("invalid evidence")
    return data


def fetch(path):
    return subprocess.check_output(["gh", "api", f"repos/{REPO}/actions/{path}"])


def completed(api, workflow, events, trigger):
    """Read completed main runs of one workflow, including an older retry."""
    runs = json.loads(api(f"workflows/{workflow}/runs?branch=main&per_page=50"))["workflow_runs"]
    # An old run can be retried long after its creation date.
    if trigger:
        triggered = json.loads(api(f"runs/{int(trigger)}"))
        runs = [triggered] + [r for r in runs if r["id"] != triggered["id"]]
    for run in runs:
        if (run["head_branch"] != "main" or run["status"] != "completed"
                or run["path"] != ".github/workflows/" + workflow
                or run["event"] not in events
                or (run["head_repository"] or {}).get("full_name") != REPO):
            continue
        if not re.fullmatch("[a-f0-9]{40}", run["head_sha"]):
            raise ValueError("invalid revision")
        yield run


def collect(directory, api=fetch):
    """Catch up recent runs, including attempts superseded by a retry."""
    directory.mkdir(exist_ok=True)
    current = profile("HEAD")
    for run in completed(api, WORKFLOW, ("schedule", "workflow_dispatch"), os.getenv("SOAK_RUN_ID")):
        number, sha = int(run["id"]), run["head_sha"]
        artifacts = None
        for attempt in range(1, run["run_attempt"] + 1):
            target = directory / f"{number}-{attempt}.json"
            if target.exists():
                continue
            path = f"runs/{number}/attempts/{attempt}"
            info = run if attempt == run["run_attempt"] else json.loads(api(path))
            jobs = json.loads(api(path + "/jobs"))["jobs"]
            if artifacts is None:
                artifacts = []
                page = 1
                while True:
                    batch = json.loads(api(f"runs/{number}/artifacts?per_page=100&page={page}"))["artifacts"]
                    artifacts.extend(batch)
                    if len(batch) < 100:
                        break
                    page += 1
            fingerprint = profile(sha)
            result = dict(run=number, attempt=attempt, sha=sha, profile=fingerprint,
                          started=info["run_started_at"], event=run["event"],
                          conclusion=info["conclusion"], lanes={})
            for key, server in LANES.items():
                job = next((j for j in jobs if j["name"] == f"Mixed traffic ({server})"
                            and j["run_attempt"] == attempt and j["head_sha"] == sha), {})
                name = f"soak-{key}-{sha}-{attempt}"
                artifact = next((a for a in artifacts if a["name"] == name), None)
                result["lanes"][key] = lane(key, job, artifact, fingerprint == current == REVIEWED,
                                            lambda i: api(f"artifacts/{int(i)}/zip"))
            target.write_text(json.dumps(result, sort_keys=True, allow_nan=False) + "\n")
