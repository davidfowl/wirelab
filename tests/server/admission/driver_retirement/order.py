"""Classify the successful retirement of an already matched busy_gap worker."""
from pathlib import Path
import subprocess
import tempfile


def _times(worker):
    try:
        verified, attempt, lo, hi = values = tuple(
            worker[key] for key in ("received", "follow", "candidate", "decision_ns"))
    except (KeyError, TypeError, IndexError) as error:
        raise ValueError("missing retirement timestamps") from error
    if any(type(x) is not int or x < 0 for x in values):
        raise ValueError("expected unsigned nanoseconds")
    if verified > attempt or lo > hi:
        raise ValueError("reversed client or worker interval")
    return values


def classify(worker):
    verified, attempt, lo, hi = _times(worker)
    if hi < verified:
        return "before_verify"
    if verified < lo and hi < attempt:
        return "between"
    if attempt < lo:
        return "after_attempt"
    return "unresolved"


def counterexample(row):
    """Find a lost attempt between two successes at the same request ordinal."""
    def group(t):
        return t["poll"], t["scan"], t["number"], classify(t)

    def pause(t):
        return t["follow"] - t["received"]

    for miss in row["misses"]:
        if "worker" not in miss:
            continue
        lost = miss["worker"]
        matches = [t for t in row["survivors"] if group(t) == group(lost)]
        if len(matches) >= 2:
            short, long = min(matches, key=pause), max(matches, key=pause)
            if pause(short) < pause(lost) < pause(long):
                return short, lost, long
    return None


def prove(workers, triples=()):
    """Instantiate the theorem with the measured bounds and the reported label."""
    lines = [Path(__file__).with_name("Order.lean").read_text(), "open Retirement"]
    for worker in workers:
        times = " ".join(map(str, _times(worker)))
        label = classify(worker)
        if label not in ("before_verify", "between", "after_attempt", "unresolved"):
            raise ValueError("unexpected retirement label")
        lines.append(f"example : Justified {times} .{label} := "
                     f"Retirement.checked {times} .{label} (by decide) (by decide) (by decide)")
    count = len(lines) - 2
    for triple in triples:
        # Have Lean subtract the measured times and check both inequalities.
        times = [_times(t) for t in triple]
        gaps = " ".join(f"({a} - {v})" for v, a, _, _ in times)
        lines.append(f"example : NoCut {gaps} := noCut _ _ _ (by decide) (by decide)")
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "Replay.lean").write_text("\n".join(lines) + "\n")
        result = subprocess.run(["lean", "Replay.lean"], cwd=tmp, timeout=120,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode or "sorry" in result.stdout or "'Retirement.checked'" not in result.stdout:
            raise ValueError(result.stdout)
    return count
