"""Separate time before client validation from time between validation and send."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from tests.library import busy_progress as progress, busy_timeline as timeline
from tests.server.admission.busy_gap import control, validate
from tests.server.admission.busy_gap.run import schedule

MS = timeline.MS
MIN_WAIT = 99 * MS + 1


def split_wait(t):
    # A candidate precedes the compare-exchange. Only the latter can
    # establish a retirement. Neither event timestamps the client's read.
    mark, received, candidate, follow = (t[k] for k in ("mark", "received", "candidate", "follow"))
    timeline.ordered(mark, candidate, t["decision_ns"])
    timeline.ordered(received, follow)
    before = max(0, min(candidate, received) - mark)
    after = max(0, candidate - max(received, mark))
    if before + after != candidate - mark:
        raise ValueError("lost part of the selected interval")
    return dict(before_verify_ns=before, after_verify_ns=after, pause_ns=follow - received,
                ticks=t["scan"] - t["stamp"], decision_before_send=t["decision_ns"] < follow,
                lower_ns=max(0, MIN_WAIT - (follow - received)) if candidate <= follow else None)


def prove(records):
    """Replay a checked trace's actual integers. Never infer eligibility from the pause."""
    lines = ["import BusyGap"]
    for t in records:
        parts = split_wait(t)
        if parts["lower_ns"] is None:
            continue
        inputs = [t[k] for k in ("mark", "stamp", "scan", "candidate", "received", "follow")]
        if any(type(x) is not int or x < 0 for x in inputs):
            raise ValueError("expected unsigned clock samples")
        lines.append(f'example : ({parts["lower_ns"]} : Nat) ≤ {parts["before_verify_ns"]} := '
                     f'BusyGap.overlap {" ".join(map(str, inputs))} ' + " ".join(["(by decide)"] * 5))
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        shutil.copy(timeline.ROOT / "lean/BusyGap.lean", work)
        (work / "Replay.lean").write_text("\n".join(lines) + "\n")
        for name in ("BusyGap", "Replay"):
            result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                                    env=dict(os.environ, LEAN_PATH=folder), timeout=120,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if result.returncode or "sorry" in result.stdout:
                raise ValueError(result.stdout)
    return len(lines) - 1


def trial(folder, settings, where, case, *, join=None):
    trace = json.loads((folder / "clients.json").read_text())
    split, logged = progress.CASES[case]
    expected = settings["other"] if where == "apart" else settings["client"]
    if (trace["mode"], trace["policy"], trace["split"], trace["client_cpus"], trace["server_cpus"]) != (
            "busy", "cancel-read", split, [settings["client"]], [expected]):
        raise ValueError("wrong schedule or affinity")
    summary, failures = progress.summarize(trace)
    summary["client_cpu_ns"] = int((folder / "client.cpu").read_text())
    if "exception" in trace:
        summary["exception"] = trace["exception"]
    summary["misses"] = []
    if summary["waiter_error"] is not None:
        summary["misses"] = failures
        return summary
    # The ordinary DLL exposes no poll event. Check only what we saw:
    # every client had begun work, and none had finished at waiter start.
    start = trace["waiter"]["start"]
    for p in trace["clients"]:
        end = p["failure"]["failed"] if "failure" in p else p["sleep"][-1][1]
        if not p["replies"][0] <= start < end:
            summary["inconclusive"] = "waiter did not overlap every client"
    if logged:
        rows = list(timeline.events(folder / "server.log"))
        try:
            if join is not None:
                summary.update(join(trace, rows))
            else:
                summary["pressure"] = validate.pressure(trace, rows)
                summary.update(progress.queue_delay(trace["waiter"], rows))
                if not failures:
                    progress.observe(trace, rows, failures)
        except (ValueError, AssertionError, KeyError, IndexError) as error:
            summary["inconclusive"] = repr(error)
    else:
        progress.check_window(trace)
        summary["server"] = trace["metrics"]
    for failure in failures:
        client = trace["clients"][failure["index"]]
        start = client["sends"][-1]
        info = dict(**failure, pause_ns=start - client["replies"][-1],
                    since_send_ns=start - client["sends"][-2], observation="unknown")
        if logged:
            try:
                if client.get("reconnected"):
                    raise ValueError("cannot attribute a replacement EOF to the original socket")
                t = validate.failure(trace, rows, failure)
                info.update(split_wait(t), observation=progress.order(t), worker=t)
            except (ValueError, AssertionError, KeyError, IndexError) as error:
                info["reason"] = repr(error)
        summary["misses"].append(info)
    return summary


def replay(root):
    settings = json.loads((root / "builds.json").read_text())
    if settings["client"] == settings["other"]:
        raise ValueError("need two different CPUs")
    missed, records = [], []
    for name, where, case in schedule():
        result = trial(root / name, settings, where, case)
        print(json.dumps(dict(name=name, **result)), flush=True)
        records.extend(m["worker"] for m in result["misses"] if "worker" in m)
        if result["failed"] or result["waiter_error"] is not None or "exception" in result or "inconclusive" in result:
            missed.append(name)
    print("Lean checked", prove(records), "intervals through candidate", file=sys.stderr)
    if missed:
        raise SystemExit("Failures or incomplete observations retained in " + ", ".join(missed))


def saved(path):
    """Check arithmetic in the published extracts. Full history needs --replay."""
    records = []
    with path.open() as file:
        for line, (name, _, case) in zip(file, schedule(), strict=True):
            row = json.loads(line)
            if row["name"] != name or row["failed"] != len(row["misses"]):
                raise ValueError("incomplete results")
            if row["replies"] + row["failed"] + row["unattempted"] != progress.SLOTS * (progress.ROUNDS + 1):
                raise ValueError("wrong total")
            for miss in row["misses"]:
                if "worker" not in miss:
                    if miss["observation"] != "unknown":
                        raise ValueError("missing worker observation")
                    continue
                t = miss["worker"]
                if not progress.CASES[case][1] or any(t[k] != miss[k] for k in ("index", "number")):
                    raise ValueError("wrong worker record")
                if progress.order(t) != miss["observation"] or any(miss[k] != v for k, v in split_wait(t).items()):
                    raise ValueError("inconsistent interval")
                records.append(t)
    return records


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    here = Path(__file__).parent
    control_row = control.replay(here / "fixture")
    print(split_wait(control_row))
    selected = [control_row]
    for name in ("placements", "repeat"):
        selected.extend(saved(here / "results" / (name + ".jsonl")))
    print("Lean checked", prove(selected), "intervals including the controlled case")
