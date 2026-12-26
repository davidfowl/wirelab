"""Keep every sleep reaching 100 ms and every failed follow-up's sleep."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import tempfile
from statistics import median

from tests.library import busy_progress as progress
from tests.server.admission.receipt_order import report as receipt
from .run import schedule

LIMIT = 100_000_000
HERE = Path(__file__).resolve().parent


def classify(sample, arm):
    if (len(sample) != {"wake": 5, "restore": 8}[arm]
            or any(type(n) is not int or n < 0 for n in sample)):
        raise ValueError("invalid sleep record")
    start, entry, deadline, woke = sample[:4]
    finish = sample[-1]
    if not start <= entry <= deadline <= woke <= finish or deadline - entry != progress.PAUSE:
        raise ValueError("wrong wake order")
    if arm == "restore":
        lo, hi, cpu = sample[4:7]
        if not woke <= lo <= hi <= finish or cpu > hi - lo:
            raise ValueError("wrong restore bracket")
    target = start + LIMIT
    if finish < target:
        return "short"
    if woke >= target:
        return "by-wake"
    if arm == "wake":
        return "after-wake"
    if lo >= target:
        return "before-restore"
    return "during" if hi >= target else "after-restore"


def collect(trace, row, arm):
    n = 0
    cpu = 0
    retained = []
    failed = {(m["index"], m["number"]) for m in row["misses"]}
    for i, peer in enumerate(trace["clients"]):
        for j, (sleep, markers) in enumerate(zip(peer["sleep"], peer.get("markers", []), strict=True), 2):
            sample = [sleep[0], *markers, sleep[1]]
            classify(sample, arm)
            if arm == "restore":
                cpu += sample[6]
            if j >= len(peer["sends"]):
                continue  # Check but exclude the last sleep without a follow-up.
            n += 1
            verified, attempt = peer["replies"][j - 1], peer["sends"][j]
            if attempt - verified >= LIMIT or (i, j) in failed:
                retained.append([i, j, sample, verified, attempt])
    row.update(included=n, retained=retained, restore_cpu_ns=cpu)


def validate(row, arm):
    failed = {m["index"]: m for m in row["misses"]}
    expected = row["replies"] + row["failed"] - 2 * progress.SLOTS
    if row["included"] != expected:
        raise ValueError("incorrect sleep denominator")
    counts = Counter()
    seen = {}
    long_pauses = 0
    ends = {}
    for i, j, sample, verified, attempt in row["retained"]:
        miss = failed.get(i)
        if (type(i) is not int or type(j) is not int or not 0 <= i < progress.SLOTS or
                not 2 <= j <= (miss["number"] if miss else progress.ROUNDS) or (i, j) in seen):
            raise ValueError("invalid peer or follow-up")
        seen[i, j] = sample
        kind = classify(sample, arm)
        # Sleep 2 is the first one. Omitted sleeps still need wall time.
        previous, end = ends.get(i, (1, row["before"][2]))
        minimum = end + (j - previous - 1) * progress.PAUSE
        if j <= previous:
            raise ValueError("follow-ups out of order")
        if (type(verified) is not int or type(attempt) is not int or
                not minimum <= verified <= sample[0] <= sample[-1] <= attempt <= row["after"][0]):
            raise ValueError("sleep outside feasible window")
        ends[i] = j, attempt
        if miss and j == miss["number"] and (verified, attempt) != (
                miss["previous"]["verified"], miss["previous"]["next"]):
            raise ValueError("wrong loss pause")
        # Use the same rounding as busy_progress.distribution. The
        # overshoot distribution includes final sleeps absent here.
        if round((attempt - verified) / progress.MS, 3) > row["pause_ms"]["100"]:
            raise ValueError("pause exceeds recorded maximum")
        overshoot = sample[-1] - sample[0] - progress.PAUSE
        if round(overshoot / progress.MS, 3) > row["sleep_overshoot_ms"]["100"]:
            raise ValueError("overshoot exceeds recorded maximum")
        long_pauses += attempt - verified >= LIMIT
        if attempt - verified < LIMIT and (not miss or j != miss["number"]):
            raise ValueError("unexpected short sample")
        counts[kind] += 1
    for i, miss in failed.items():
        if miss["number"] > 1:
            sample = seen.get((i, miss["number"]))
            if not sample or [sample[0], sample[-1]] != miss["sleep"]:
                raise ValueError("unmatched loss")
    if long_pauses != row["pauses_at_least_100ms"]:
        raise ValueError("long pause count mismatch")
    # The 128 threads share the process. Each measured bracket is
    # disjoint on its own thread. Include even the trailing sleep here.
    cpu = row["restore_cpu_ns"]
    if (type(cpu) is not int or not 0 <= cpu <= row["client_cpu_ns"] or
            (arm == "wake" and cpu) or
            (arm == "restore" and sum(s[6] for s in seen.values()) > cpu)):
        raise ValueError("restore CPU exceeds enclosing counter")
    return counts


def metadata(settings):
    keys = {"Example.dll", "Http11.dll", "Meter.dll", "restore.so", "sleep_return.so", "idle_slots.py"}
    if (settings["client"] == settings["other"] or set(settings["builds"]) != keys or
            any(not re.fullmatch("[0-9a-f]{64}", h) for h in settings["builds"].values())):
        raise ValueError("incorrect affinity or builds")


def replay(folder):
    settings = json.loads((folder / "builds.json").read_text())
    metadata(settings)
    losses = []
    claims = []
    for name, case, arm in schedule():
        path = folder / name
        row = receipt.record(path, settings, name, case)
        collect(json.loads((path / "clients.json").read_text()), row, arm)
        print(json.dumps(row), flush=True)
        claims.extend(receipt.check(row, name))
        validate(row, arm)
        if row["failed"] or "inconclusive" in row:
            losses.append(name)
    receipt.prove(claims)
    if losses:
        raise SystemExit("Loss or incomplete evidence in " + ", ".join(losses))


def prove_crossings(samples):
    # Check the premises too. An implication alone can hold vacuously.
    source = (HERE / "Restore.lean").read_text()
    rows = []
    for start, _, _, _, lo, hi, _, finish in samples:
        rows.append(f"example : {lo} < ({start} : Nat) + Restore.threshold ∧ "
                    f"{start} + Restore.threshold ≤ {hi} := "
                    f"(Restore.checked {start} {lo} {hi} {finish} (by decide) (by decide) "
                    "(by decide)).2.1.mp (by decide)")
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "Crossings.lean"
        path.write_text(source + "\n" + "\n".join(rows) + "\n")
        result = subprocess.run(["lean", path], capture_output=True, text=True, timeout=120)
        if result.returncode or "sorry" in result.stdout:
            raise ValueError(result.stdout + result.stderr)


def saved(label):
    settings = json.loads((HERE / (label + ".json")).read_text())
    metadata(settings)
    rows = []
    claims = []
    with (HERE / (label + ".jsonl")).open() as log:
        for row, (name, case, arm) in zip(map(json.loads, log), schedule(), strict=True):
            claims.extend(receipt.check(row, name))
            counts = validate(row, arm)
            rows.append((case, arm, row, counts))
    receipt.prove(claims)
    prove_crossings([s for _, arm, r, _ in rows for _, _, s, _, _ in r["retained"]
                     if classify(s, arm) == "during"])
    for case in ("observed", "pipelined"):
        for arm in ("wake", "restore"):
            group = [r for c, a, r, _ in rows if (c, a) == (case, arm)]
            counts = sum((n for c, a, _, n in rows if (c, a) == (case, arm)), Counter())
            print(label, case, arm, dict(counts))
            print({k: sum(r[k] for r in group) for k in (
                "replies", "failed", "unattempted", "included", "pauses_at_least_100ms")})
            print("median client/server CPU ms, waiter ms", median(r["client_cpu_ns"] for r in group) / 1e6,
                  median(r["server"]["cpu_ns"] for r in group) / 1e6, median(r["waiter_ms"] for r in group))
            during = [s for r in group for _, _, s, _, _ in r["retained"] if classify(s, arm) == "during"]
            overlap = Counter()
            for r in group:
                for _, _, s, _, _ in r["retained"]:
                    if classify(s, arm) != "during":
                        continue
                    at = s[0] + LIMIT
                    if "pressure" not in r:
                        overlap["unknown"] += 1
                    elif at < r["pressure"]["poll_ns"]:
                        overlap["before poll"] += 1
                    elif at > r["pressure"]["accept_ns"]:
                        overlap["after accept"] += 1
                    else:
                        overlap["poll to accept"] += 1
            if during:
                print("crossing vs server", dict(overlap))
                print("crossing medians ns, wall and thread CPU",
                      median(s[5] - s[4] for s in during), median(s[6] for s in during))
            for r in group:
                if "inconclusive" in r:
                    print(r["name"], r["inconclusive"])
                for m in r["misses"]:
                    pair = (m["index"], m["number"])
                    print(r["name"], pair, m["order"], m["pause_ns"],
                          [s for i, j, s, _, _ in r["retained"] if (i, j) == pair])


if __name__ == "__main__":
    for label in ("first", "repeat", "integration", "rerun"):
        saved(label)
