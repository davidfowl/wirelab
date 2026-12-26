"""Replay the peer and exchange before interpreting either clock."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.library import busy_progress as progress, busy_timeline as timeline
from tests.server.admission.busy_gap import validate
from tests.server.admission.busy_gap.report import split_wait, trial
from tests.server.admission.receive_stamps import report as receive, summary
from tests.server.admission.receive_stamps.stamps import bounds
from .run import schedule

HERE = Path(__file__).resolve().parent


def classify(lo, hi, verified, follow, candidate, decision):
    timeline.ordered(lo, hi, verified, follow)
    timeline.ordered(candidate, decision)
    if decision < lo:
        return "before receipt"
    if hi < candidate and decision < verified:
        return "before verification"
    if verified < candidate and decision < follow:
        return "after verification"
    if follow < candidate:
        return "after attempt"
    return "unresolved"


def join(worker, previous):
    if (worker["index"], worker["number"], worker["port"], worker["send"],
            worker["received"], worker["follow"]) != (
            previous["index"], previous["number"] + 1, previous["port"], previous["start"],
            previous["verified"], previous["next"]):
        raise ValueError("different peer or exchange")
    if (worker["decision"] != "retire" or worker["mark"] // timeline.MS != worker["stamp"]
            or worker["observed"] != worker["stamp"] or
            not worker["poll"] // timeline.MS <= worker["scan"] <= worker["candidate"] // timeline.MS or
            worker["scan"] - worker["stamp"] < progress.idle_slots.IDLE_MS):
        raise ValueError("invalid idle retirement")
    timeline.ordered(*(worker[key] for key in ("send", "read", "resume", "respond", "replied",
                     "mark", "poll", "candidate", "decision_ns", "read_cancel", "shutdown", "close", "release")))
    timeline.ordered(worker["respond"], previous["hi"], worker["received"], worker["follow"], worker["eof"])
    if "sent" in worker:
        timeline.ordered(worker["follow"], worker["sent"], worker["eof"])
    # The completed write and idle mark may follow kernel receipt. Do not
    # place them before the packet or equate either with verification.
    times = (previous["lo"], previous["hi"], previous["verified"], previous["next"],
             worker["candidate"], worker["decision_ns"])
    return classify(*times), times


def control(folder, held):
    trace = json.loads((folder / "clients.json").read_text())
    if trace["mode"] != "late" or trace["held"] is not held or trace["policy"] != "cancel-read":
        raise ValueError("unexpected control")
    rows = list(timeline.events(folder / "server.log"))
    t = timeline.inspect(trace, rows)
    validate.final_wait([e for e in rows if e.port == t["port"]], t["mark"], 1)
    timeline.ordered(trace["before"][2], t["send"], t["eof"], trace["after"][0])
    lo, hi = bounds(trace["before"], trace["after"], trace["packet"], t["send"], t["received"])
    previous = dict(index=0, port=trace["clients"][0]["port"], number=0, start=t["send"],
                    verified=t["received"], next=t["follow"], lo=lo, hi=hi)
    result = join(t, previous)
    timeline.ordered(t["close"], t["received"] if held else t["follow"])
    if result[0] != ("before verification" if held else "after verification"):
        raise ValueError("wrong side of verification")
    return result


def record(folder, settings, name, case):
    trace = json.loads((folder / "clients.json").read_text())
    progress.check_window(trace)
    row = trial(folder, settings, "apart", case)
    if trace["reader"] != "stamp" or trace["client_cpu_ns"] != row["client_cpu_ns"]:
        raise ValueError("wrong driver")
    row.update(name=name, before=trace["before"], after=trace["after"], server=trace["metrics"],
               throttles=trace["throttles"])
    row.update(receive.summary(list(receive.intervals(trace)), row["misses"]))
    for miss in row["misses"]:
        if miss["number"] > 1:
            miss["sleep"] = trace["clients"][miss["index"]]["sleep"][miss["number"] - 2]
        if "worker" in miss:
            miss["order"] = join(miss["worker"], miss["previous"])[0]
        else:
            miss["order"] = "unresolved"
    return row


def check(row, name):
    # Keep a failed pressure check visible separately from receipt evidence.
    summary.validate({k: v for k, v in row.items() if k != "inconclusive"}, name)
    if "inconclusive" not in row:
        pressure = row["pressure"]
        poll, accept = pressure["poll_ns"], pressure["accept_ns"]
        timeline.ordered(row["before"][2], poll, accept, row["after"][0])
        if (pressure["slots"] != progress.SLOTS or not 0 <= pressure["slot"] < progress.SLOTS or
                poll >= accept or (accept - poll) / timeline.MS != row["poll_to_accept_ms"] or
                row["start_to_accept_ms"] < row["poll_to_accept_ms"] or row["accept_to_reply_ms"] < 0 or
                not math.isclose(row["start_to_accept_ms"] + row["accept_to_reply_ms"],
                                 row["waiter_ms"], abs_tol=0.000500001)):
            raise ValueError("invalid pressure interval")
    for miss in row["misses"]:
        if "worker" not in miss:
            if miss["order"] != "unresolved" or "reason" not in miss:
                raise ValueError("missing retirement")
            continue
        t = miss["worker"]
        result = join(t, miss["previous"])
        if (result[0] != miss["order"] or t["mode"] != "busy" or t["eof"] != miss["failed"]
                or not 0 <= t["slot"] < progress.SLOTS or miss["error"] != "AssertionError(b'')"):
            raise ValueError("wrong loss attribution")
        if (miss["observation"] != progress.order(t) or
                any(miss[k] != v for k, v in split_wait(t).items())):
            raise ValueError("inconsistent worker summary")
        if "pressure" in row:
            pressure = row["pressure"]
            timeline.ordered(pressure["poll_ns"], t["poll"], pressure["accept_ns"])
            if t["slot"] == pressure["slot"]:
                timeline.ordered(t["release"], pressure["accept_ns"])
            if t["waiter_accept"] != pressure["accept_ns"]:
                raise ValueError("wrong waiter")
        yield result


def prove(samples):
    # Apply the particular implication used by Python, including its strict
    # premises. A true implication alone would also pass for a false premise.
    claims = {
        "before receipt": ("1", "c < p"),
        "before verification": ("2.1", "p < c ∧ c < {v}"),
        "after verification": ("2.2.1", "{v} < c ∧ c < {f}"),
        "after attempt": ("2.2.2", "{f} < c"),
    }
    lines = ["import Order"]
    for i, (label, times) in enumerate(samples):
        if any(type(t) is not int or t < 0 for t in times):
            raise ValueError("invalid timestamp")
        lo, hi, v, f, a, b = times
        lines.append(f"def check{i} := Order.checked {lo} {hi} {v} {f} {a} {b}" + " (by decide)" * 4)
        if label != "unresolved":
            projection, claim = claims[label]
            lines.append(f"example (p c : Nat) (l : {lo} ≤ p) (h : p ≤ {hi}) (x : {a} ≤ c) (y : c ≤ {b}) : "
                         + claim.format(v=v, f=f) + f" := (check{i} p c l h x y).{projection} (by decide)")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "Order.lean", work)
        (work / "Replay.lean").write_text("\n".join(lines) + "\n")
        for module in ("Order", "Replay"):
            result = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"], cwd=work,
                                    env=dict(os.environ, LEAN_PATH=tmp), timeout=90, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if result.returncode or "sorry" in result.stdout:
                raise ValueError(result.stdout)


def replay(folder):
    settings = json.loads((folder / "builds.json").read_text())
    if settings["client"] == settings["other"]:
        raise ValueError("expected separate CPUs")
    samples = [control(folder / name, name == "held") for name in ("verified", "held")]
    losses = []
    for name, case in schedule():
        row = record(folder / name, settings, name, case)
        print(json.dumps(row), flush=True)
        samples.extend(check(row, name))
        if row["failed"] or "inconclusive" in row:
            losses.append(name)
    prove(samples)
    if losses:
        raise SystemExit("Loss or incomplete evidence in " + ", ".join(losses))
