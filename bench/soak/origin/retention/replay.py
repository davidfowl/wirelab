"""Compare quiet readings without treating a returning body permit as a freed page."""
from collections import Counter
import gzip
import json
from pathlib import Path
from statistics import median
import sys

from bench.soak import run
from bench.soak.origin import outcomes, recovery, sockets
from .capture import COUNTS, LANGUAGES, RECORDS, driver


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as data:
        return json.load(data)


def check_wave(name, row, startup, number, socket_misses):
    # Native Rattle keeps two descriptors per socket. Count both and check
    # inode pairs as well as independent TCP state and the credit balance.
    baseline = startup["sockets"]
    copies = 2 if name == "Rattle" else 1
    require(type(row["queries"]) is int and row["queries"] >= len(driver.STAGES), "missing credit queries")
    for sample, (stage, held) in zip(row["samples"], driver.STAGES, strict=True):
        require(sample["stage"] == stage and sample["free"] == run.BUDGET - held * driver.SIZE,
                f"{stage} credit")
        require(sample["active"] == held and not sample["queued"] and not sample["pending_bytes"],
                f"{stage} TCP state")
        driver.validate_fds(sample, startup["listener"])
        counts = Counter(sample["socket_fds"].values())
        require(set(counts.values()) == {copies}, f"{stage} socket references")
        expected = baseline + copies * held
        if sample["sockets"] != expected:
            # Keep going so a subsequent quiet reading is visible. Every
            # mismatch still makes the command fail, even if it clears.
            socket_misses.append((number, stage, expected, sample["sockets"]))
    require(row["refusal"] == [503] and row["finished"] == driver.COUNT, "wrong application results")
    require(0 < row["recovery_ns"] <= recovery.LIMIT_NS, "recovery deadline")


def summarize(report):
    name, rows = report["server"], report["waves"]
    kit = json.loads((RECORDS / "load" / (LANGUAGES[name] + ".json")).read_bytes())
    inputs = report["inputs"]
    require(inputs["build"] == kit["revision"] and inputs["files"] == kit["files"]
            and f'{inputs["nginx"]}  peers/nginx/objs/nginx' in
            (RECORDS / "interop/SHA256SUMS").read_text().splitlines(), "wrong build")
    # The original short capture had a fixed length and no planned field.
    count = report.get("planned", 40)
    require(type(count) is int and count in COUNTS and len(rows) == count and report["cadence"] in (3, 30),
            "incomplete experiment")
    require(report["drained"] is True and report["checked_after"] is True, "did not drain")
    startup = report["startup"]
    listener = startup["listener"]
    sockets.validate(listener)
    require(listener["port"] == report["origin_port"] and recovery.idle(startup), "startup")
    ceiling = run.PLAN_KIB[name](startup["rollup"]["rss_kib"])
    points, quiet, drops = [], [], []
    thread_misses, socket_misses = [], []

    def inspect(sample):
        require(sample["listener"] == listener, "listener changed")
        fields = [sample["rss_kib"], sample["hwm_kib"]]
        if "rollup" in sample:
            fields.append(sample["rollup"]["rss_kib"])
        require(all(type(n) is int and 0 < n <= ceiling for n in fields), "process memory ceiling")
        require(sample["hwm_kib"] >= sample["rss_kib"], "RSS above reported peak")
        if points and sample["hwm_kib"] < points[-1]["hwm_kib"]:
            drops.append(points[-1]["hwm_kib"] - sample["hwm_kib"])
        points.append(sample)

    inspect(startup)
    end = startup["rollup"]["ended_ns"]
    require(0 < startup["rollup"]["began_ns"] <= end, "startup reading")
    require(startup["sockets"] <= startup["fds"] <= 512, "startup descriptors")
    for i, row in enumerate(rows, 1):
        check_wave(name, row, startup, i, socket_misses)
        for sample in row["samples"]:
            inspect(sample)
        point = row["quiet"]
        inspect(point)
        snap = point["rollup"]
        require(end <= row["start_ns"] < row["idle_ns"] <= snap["began_ns"] - 2_000_000_000
                and snap["began_ns"] <= snap["ended_ns"], "wrong quiet interval")
        # The recorder starts the schedule after reading the startup page tables.
        due = startup["rollup"]["ended_ns"] + i * report["cadence"] * 10**9
        require(snap["began_ns"] >= due, "earlier than scheduled")
        end = snap["ended_ns"]
        require(recovery.idle(point) and point["sockets"] == startup["sockets"], "socket recovery")
        require(0 < point["threads"] and point["sockets"] <= point["fds"] <= 512, "resource count")
        require(point["fds"] == startup["fds"], "quiet file descriptors changed")
        quiet.append(point)
        if run.staying(name, quiet, quiet[0]["threads"]):
            thread_misses.append(len(quiet))

    expected = "".join(f"{i} GET /echo PASSED 127.0.0.1:{listener['port']} 200 200\n"
                       for i in range(1, count * 2 + 1))
    require(report["attempt_log"] == expected, "wrong proxy attempts")
    totals = outcomes.validate(name, report["outcomes"])
    queries = sum(w["queries"] for w in rows)
    require(totals["Completed"] == count * (driver.COUNT + 2) + queries
            and totals["Overloaded"] == totals["TransportFailed"] == count
            and sum(totals.values()) == totals["Completed"] + 2 * count, "exchange outcomes")

    rss = [p["rollup"]["rss_kib"] for p in quiet]
    medians = [median(rss[i:i + 10]) for i in range(0, count, 10)]
    # Keep the cold-start signal visible beside the independent late comparison.
    cold = [row["quiet"]["rss_kib"] for row in rows[:20]]
    return dict(server=name, waves=count, cadence=report["cadence"], ceiling_kib=ceiling,
                elapsed_seconds=round((end - rows[0]["start_ns"]) / 1e9, 2),
                cold_growth_percent=round(100 * (max(cold[10:]) / max(cold[:10]) - 1), 2),
                socket_misses=socket_misses, thread_misses=thread_misses,
                peak_fds=max(p["fds"] for p in points),
                peak_kib=max(max(p["hwm_kib"], p["rss_kib"], p.get("rollup", {}).get("rss_kib", 0))
                             for p in points),
                hwm_drops=len(drops), largest_drop_kib=max(drops, default=0),
                medians_kib=medians, final_kib=rss[-1],
                final_vs_21_30_percent=round(100 * (medians[-1] / medians[2] - 1), 2),
                review_growth=max(medians[3:]) > run.GROWTH * medians[2],
                max_recovery_ms=max(w["recovery_ns"] for w in rows) / 1e6)


def flagged(result):
    return bool(result["review_growth"] or result["thread_misses"] or result["socket_misses"])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("expected capture files")
    results = [summarize(read(Path(path))) for path in sys.argv[1:]]
    for result in results:
        print(json.dumps(result))
    if any(map(flagged, results)):
        raise SystemExit("review memory, thread or socket observations")
