"""Manual hosted check. Use existing workload and same-run event joins."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time
import traceback

from tests.library import busy_progress as busy, idle_slots
from tests.server.admission import busy_probe
from tests.server.admission.blood_busy import report, run as blood
from tests.server.admission.blood_timing import probe
from tests.server.admission.blood_timing.replay import events, owners
from tests.server.admission.busy_gap import report as gap
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.metrics import monitor
from . import reuse


def cases():
    return [c for c in blood.schedule() if not c["split"] and not c["hold_ms"]]


def passed(row, slots):
    return (row["replies"] == slots * 41 and row["failed"] == row["unattempted"] == 0
            and row["waiter_ms"] is not None and row["waiter_ok"] and row["complete"])


def counts(summary):
    return dict(replies=summary["replies"], failed=summary["failed"],
                unattempted=summary["unattempted"], waiter_ms=summary["waiter_ms"],
                waiter_ok=summary["waiter_error"] is None)


def csharp(summary, logged):
    row = counts(summary)
    row.update(complete="exception" not in summary and "inconclusive" not in summary,
               client_cpu_ms=summary["client_cpu_ns"] / busy.MS,
               sleep_late_p99_ms=(summary["sleep_overshoot_ms"] or {}).get("99"),
               pause_max_ms=(summary["pause_ms"] or {}).get("100"),
               reply_p99_ms=(summary["reply_ms"] or {}).get("99"))
    if logged:
        row.update(start_to_accept_ms=summary.get("start_to_accept_ms"),
                   accept_to_reply_ms=summary.get("accept_to_reply_ms"),
                   pressure_slots=summary.get("pressure", {}).get("slots"))
        row["complete"] &= row["pressure_slots"] == busy.SLOTS and row["start_to_accept_ms"] is not None
        workers = [m["worker"] for m in summary["misses"] if "worker" in m]
        row.update(joined=len(workers),
                   retired_before_attempt=sum(w["decision_ns"] < w["follow"] for w in workers),
                   before_verify_ms=[gap.split_wait(w)["before_verify_ns"] / busy.MS for w in workers])
    elif "server" in summary:
        meter = summary["server"]
        row.update(server_cpu_ms=meter["cpu_ns"] / busy.MS, peak_kib=meter["peak_rss_bytes"] / 1024)
    else:
        row["complete"] = False
    return row


def blood_row(trace, summary):
    row = counts(summary)
    start = trace["waiter"]["start"]
    row.update(complete="exception" not in trace and all(
        p["replies"][0] <= start < p["sleep"][-1][1] for p in trace["clients"]),
        client_cpu_ms=summary["client_ms"], server_cpu_ms=summary["server_us"] / 1000)
    for key in ("peak_kib", "sleep_late_p99_ms", "pause_max_ms", "reply_p99_ms", "starts",
                "retired_before_attempt", "waiter_enter_ms", "enter_to_reply_ms"):
        if key in summary:
            row[key] = summary[key]
    if trace["logged"]:
        live = set(owners(events(trace["events"]), start))
        row["pressure_slots"] = len(live)
        row["complete"] &= live == {p["port"] for p in trace["clients"]}
        row["complete"] &= row.get("starts") == row["replies"] and "waiter_enter_ms" in row
    return row


def build(name, work):
    if name == "blood":
        ordinary = probe.ROOT / "examples/blood/hello"
        logged = probe.build(work / "logged", "hello")
        return ordinary, logged, None, dict(ordinary=digest(ordinary), logged=digest(logged))
    hook = monitor.build(work)
    logged = busy_probe.build(work, handover=True)
    ordinary = Path(busy.COMMAND[1])
    hashes = {key: [digest(path), digest(path.with_name("Http11.dll"))]
              for key, path in (("ordinary", ordinary), ("logged", logged))}
    config = reuse.meter_config(ordinary, work)
    return ordinary, logged, hook, dict(hashes, meter=digest(hook), meter_config=digest(config))


def trial(name, folder, case, cpus, app, hook):
    cpu = cpus[int(case["apart"])]
    trace = case.copy()
    row = dict(case, passed=False)
    try:
        if name == "blood":
            blood.launch(app, cpu, trace, folder)
            row.update(blood_row(trace, report.summarize(trace, case, cpus)))
        else:
            start = time.process_time_ns()
            busy.workload(folder, split=False, hook=hook, probe=app if case["logged"] else None,
                          server_cpu=cpu, runtime_config=folder.parent / "meter.runtimeconfig.json")
            (folder / "client.cpu").write_text(str(time.process_time_ns() - start))
            trace = json.loads((folder / "clients.json").read_text())
            summary = gap.trial(folder, dict(client=cpus[0], other=cpus[1]),
                                "apart" if case["apart"] else "together",
                                "observed" if case["logged"] else "ordinary", join=reuse.join)
            row.update(csharp(summary, case["logged"]))
            row.update(reuse.client_counts(trace))
            if "dispatches" in summary:
                row.update(dispatches=summary["dispatches"], pressure_source=summary["pressure_source"])
        row["passed"] = passed(row, idle_slots.SLOTS[name])
    except Exception as error:
        # An incomplete join must fail. Keep usable client counts and run the other cases.
        frame = traceback.extract_tb(error.__traceback__)[-1]
        row.update(complete=False, error=type(error).__name__, line=frame.lineno,
                   source=Path(frame.filename).name)
        try:
            if name == "csharp" and (folder / "clients.json").exists():
                trace = json.loads((folder / "clients.json").read_text())
            row.update(counts(busy.summarize(trace, slots=idle_slots.SLOTS[name])[0]))
        except (ValueError, KeyError, IndexError, TypeError, AssertionError):
            pass
    if "clients" in trace:
        row["eofs"] = sum(p.get("failure", {}).get("error") == "AssertionError(b'')" for p in trace["clients"])
        row["miss_pause_ms"] = [(p["sends"][-1] - p["replies"][-1]) / busy.MS
                                for p in trace["clients"] if "failure" in p and p["replies"]]
    return row


def run(name, output):
    original = os.sched_getaffinity(0)
    cpus = sorted(original)[:2]
    if len(cpus) < 2 or time.get_clock_info("monotonic").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise RuntimeError("need two CPUs and the Linux monotonic clock")
    if not __debug__ or (busy.SLOTS, blood.SLOTS, busy.ROUNDS, idle_slots.BUSY_PAUSE_MS,
                         idle_slots.IDLE_MS) != (128, 8, 40, 30, 100):
        raise RuntimeError("expected the original busy workload with assertions on")
    results = []
    with tempfile.TemporaryDirectory() as tmp, output.open("x") as stream:
        work = Path(tmp)
        ordinary, logged, hook, hashes = build(name, work)
        print(json.dumps(dict(server=name, builds=hashes, cpus=cpus, slots=idle_slots.SLOTS[name],
                              revision=os.environ.get("GITHUB_SHA"))), file=stream, flush=True)
        try:
            os.sched_setaffinity(0, {cpus[0]})
            for i, case in enumerate(cases()):
                app = logged if case["logged"] else ordinary
                row = trial(name, work / str(i), case, cpus, app, hook)
                results.append(row["passed"])
                print(json.dumps(row), file=stream, flush=True)
                print(name, json.dumps(row), flush=True)
        finally:
            os.sched_setaffinity(0, original)
    if len(results) != 8 or not all(results):
        raise SystemExit(f"{name} passed {sum(results)}/8 launches")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=("csharp", "blood"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.server, args.output)
