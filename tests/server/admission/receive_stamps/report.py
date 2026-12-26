"""Replay packet observations without inventing a worker timestamp."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tests.library import busy_progress as progress
from tests.server.admission.busy_gap.report import trial
from .stamps import bounds

THRESHOLD = 100_000_000


def classify(row):
    pause = row["next"] - row["verified"]
    if pause >= THRESHOLD:
        return "pause"
    if row["next"] - row["hi"] >= THRESHOLD:
        return "before_verification"
    if row["next"] - row["lo"] >= THRESHOLD:
        return "ambiguous"
    return "short"


def intervals(trace):
    """One observation per verified incumbent reply, including the last."""
    before, after = trace["before"], trace["after"]
    waiter = trace["waiter"]
    peers = trace["clients"]
    packets = trace["packets"]
    if set(packets) != {str(peer["port"]) for peer in [*peers, waiter]}:
        raise ValueError("wrong socket set")
    progress.timeline.ordered(trace["start_ns"], before[0], before[2], after[0], after[2], trace["end_ns"])
    if "error" not in waiter:
        stamp, = packets[str(waiter["port"])]
        # A fast response may arrive before sendall returns. The waiter
        # records only connection and send completion, so use the former.
        bounds(before, after, stamp, waiter["connected"], waiter["received"])
    for index, peer in enumerate(peers):
        stamps = packets[str(peer["port"])]
        starts = peer["sends"]
        for i, (packet, verified) in enumerate(zip(stamps, peer["replies"], strict=True)):
            start = starts[i]
            progress.timeline.ordered(before[2], start, verified, after[0])
            lo, hi = bounds(before, after, packet, start, verified)
            row = dict(index=index, number=i, port=peer["port"], start=start, lo=lo,
                       hi=hi, verified=verified, packet=packet)
            if i + 1 < len(starts):
                row["next"] = starts[i + 1]
                row["kind"] = classify(row)
            yield row


def summary(rows, failures):
    follows = [row for row in rows if "next" in row]
    worst = max(follows, key=lambda row: row["verified"] - row["hi"])
    by_request = {(r["index"], r["number"] + 1): r for r in follows}
    for failure in failures:
        failure["previous"] = by_request[failure["index"], failure["number"]]
    kinds = {kind: sum(r["kind"] == kind for r in follows)
             for kind in ("pause", "before_verification", "ambiguous", "short")}
    return dict(stamps=len(rows), gaps=kinds, worst=worst,
                max_width_ns=max(r["hi"] - r["lo"] for r in rows),
                to_packet_ms=progress.distribution([r["lo"] - r["start"] for r in rows]),
                to_verified_ms=progress.distribution([r["verified"] - r["hi"] for r in rows]))


def prove(samples):
    lines = ["import Receive"]
    for i, r in enumerate(samples):
        times = [r[k] for k in ("start", "lo", "hi", "verified", "next")]
        if any(type(t) is not int or t < 0 for t in times):
            raise ValueError("invalid timestamp")
        lines.append(f"def replay{i} := Receive.checked " + " ".join(map(str, times)) + " (by decide)" * 4)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        shutil.copy(Path(__file__).with_name("Receive.lean"), work)
        (work / "Replay.lean").write_text("\n".join(lines) + "\n")
        for name in ("Receive", "Replay"):
            run = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                                 env=dict(os.environ, LEAN_PATH=temp), timeout=90,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if run.returncode or "sorry" in run.stdout:
                raise ValueError(run.stdout)


def replay(root):
    from .run import schedule

    settings = json.loads((root / "builds.json").read_text())
    if settings["client"] == settings["other"]:
        raise ValueError("expected separate CPUs")
    missed, samples = [], []
    for name, case, mode in schedule():
        folder = root / name
        result = trial(folder, settings, "apart", case)
        trace = json.loads((folder / "clients.json").read_text())
        progress.check_window(trace)
        if trace["reader"] != mode or result["client_cpu_ns"] != trace["client_cpu_ns"]:
            raise ValueError("wrong reader or client CPU")
        if mode == "stamp":
            result.update(before=trace["before"], after=trace["after"])
            result.update(summary(list(intervals(trace)), result["misses"]))
            samples.append(result["worst"])
            samples.extend(m["previous"] for m in result["misses"])
        elif any(k in trace for k in ("packets", "before", "after")):
            raise ValueError("unexpected stamps in plain run")
        for miss in result["misses"]:
            if miss["number"] > 1:
                miss["sleep"] = trace["clients"][miss["index"]]["sleep"][miss["number"] - 2]
        print(json.dumps(dict(name=name, throttles=trace["throttles"], **result)))
        if (result["failed"] or result["waiter_error"] is not None
                or "exception" in result or "inconclusive" in result):
            missed.append(name)
    prove(samples)
    if missed:
        raise SystemExit("Lost replies or incomplete runs in " + ", ".join(missed))
