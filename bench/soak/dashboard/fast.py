"""Track the selected checks in each fast workflow attempt, without reading logs."""
import csv
from datetime import datetime
import json
import os

from .record import completed, fetch

WORKFLOW = "fast-checks.yml"
# Match exact step names. A renamed or ambiguous step needs review.
STEPS = {
    "csharp": ("C# · .NET 11", "C# server · .NET 11"),
    "blood": ("Blood · native", "Blood server · native"),
    "rattle": ("Rattle · rustc compatibility", "Rattle source · rustc compatibility only"),
    "lean": ("Lean · body credit", "Lean · body credit and refund controls"),
    "tlc": ("TLC · admission", "TLC · concurrent admission and counterexamples"),
}


def duration(item):
    if not item.get("started_at") or not item.get("completed_at"):
        return None
    start, end = (datetime.fromisoformat(item[k].replace("Z", "+00:00"))
                  for k in ("started_at", "completed_at"))
    return int((end - start).total_seconds()) if end >= start else None


def extract(jobs, sha, attempt):
    matches = [j for j in jobs if j["name"] == "quick" and j["head_sha"] == sha
               and j["run_attempt"] == attempt and j["status"] == "completed"]
    job = matches[0] if len(matches) == 1 else {}
    result = dict(job=job.get("id"), seconds=duration(job), checks={})
    for key, (_, name) in STEPS.items():
        steps = [s for s in (job.get("steps") or []) if s["name"] == name]
        step = steps[0] if len(steps) == 1 else {}
        status = step.get("conclusion") or "missing"
        seconds = duration(step) if status in ("success", "failure") else None
        result["checks"][key] = dict(status=status, seconds=seconds)
    return result


def collect(directory, api=fetch):
    directory.mkdir(exist_ok=True)
    for run in completed(api, WORKFLOW, ("push", "workflow_dispatch"), os.getenv("FAST_RUN_ID")):
        number, sha = int(run["id"]), run["head_sha"]
        for attempt in range(1, run["run_attempt"] + 1):
            target = directory / f"{number}-{attempt}.json"
            if target.exists():
                continue
            path = f"runs/{number}/attempts/{attempt}"
            info = run if attempt == run["run_attempt"] else json.loads(api(path))
            jobs = json.loads(api(path + "/jobs"))["jobs"]
            item = dict(run=number, attempt=attempt, sha=sha, event=run["event"],
                        started=info["run_started_at"] or run["created_at"], conclusion=info["conclusion"],
                        **extract(jobs, sha, attempt))
            target.write_text(json.dumps(item, sort_keys=True) + "\n")


def history(folder):
    items = sorted((json.loads(p.read_text()) for p in (folder / "checks").glob("*.json")),
                   key=lambda i: (i["started"], i["run"], i["attempt"]))
    with (folder / "checks.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["started_utc", "run", "attempt", "event", "sha", "workflow", "job_id",
                         "job_seconds", "check", "status", "step_seconds"])
        for i in items:
            for key, (label, _) in STEPS.items():
                check = i["checks"][key]
                writer.writerow([i["started"], i["run"], i["attempt"], i["event"], i["sha"],
                                 i["conclusion"], i["job"], i["seconds"], label, check["status"], check["seconds"]])
    return items
