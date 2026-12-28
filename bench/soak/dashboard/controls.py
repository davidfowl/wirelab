"""Track the scheduled run of the controls, one row per part, without reading logs."""
import json
import os

from .fast import duration
from .record import completed, fetch

WORKFLOW = "controls.yml"
PARTS = (*(f"Part {n} of 4" for n in range(1, 5)), "Other commands 1 of 2", "Other commands 2 of 2")


def extract(jobs, sha, attempt):
    """A part that is absent, repeated or from another attempt is missing."""
    result = {}
    for name in PARTS:
        matches = [j for j in jobs if j["name"] == name and j["head_sha"] == sha
                   and j["run_attempt"] == attempt and j["status"] == "completed"]
        job = matches[0] if len(matches) == 1 else {}
        result[name] = dict(job=job.get("id"), status=job.get("conclusion") or "missing", seconds=duration(job))
    return result


def collect(directory, api=fetch):
    directory.mkdir(exist_ok=True)
    for run in completed(api, WORKFLOW, ("schedule", "workflow_dispatch"), os.getenv("CONTROLS_RUN_ID")):
        number, sha = int(run["id"]), run["head_sha"]
        for attempt in range(1, run["run_attempt"] + 1):
            target = directory / f"{number}-{attempt}.json"
            if target.exists():
                continue
            path = f"runs/{number}/attempts/{attempt}"
            info = run if attempt == run["run_attempt"] else json.loads(api(path))
            jobs = json.loads(api(path + "/jobs"))["jobs"]
            item = dict(run=number, attempt=attempt, sha=sha, started=info["run_started_at"] or run["created_at"],
                        conclusion=info["conclusion"], parts=extract(jobs, sha, attempt))
            target.write_text(json.dumps(item, sort_keys=True) + "\n")


def history(folder):
    return sorted((json.loads(p.read_text()) for p in (folder / "controls").glob("*.json")),
                  key=lambda i: (i["started"], i["run"], i["attempt"]))
