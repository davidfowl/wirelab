"""Check the archived native decisions and separate the two clocks."""
from pathlib import Path

from ...clock.replay import ordered, read, require
from ..attribution.trace import decisions
from ..gap.identity import capture, replay
from ..replay import audit
from .run import schedule

HERE = Path(__file__).parent
MS = 1_000_000


def thresholds(triples):
    return decisions([(0, *triple) for triple in triples], program=HERE / "Floor.lean")

def check_wave(row):
    replay.clients(row)
    if "events" not in row:
        return [], None
    samples = replay.workers(row)

    def stamp(name):
        return max(e[0] for e in row["events"] if e[2] == 2 and e[3] == name)

    if samples:
        # Floor.budget. Excess over nominal poll bounds includes all
        # interference. Count through the client's fully checked response.
        (mine, first, ma), (_, second, mb) = samples
        start = row["start_ns"]
        ready = max(start, mine + 600 * MS)
        ordered([mine, start, ready, first, second, row["received_ns"]])
        require(first >= ma + 100 * MS and second >= mb + 100 * MS, "recent handover")
        excess = (max(0, first - ready - 100 * MS) + max(0, second - first - 50 * MS)
                  + row["received_ns"] - second)
        require(excess < 250 * MS, "insufficient admission slack")
        return samples, excess
    # Floor.arrival. Handler entry is a conservative upper bound on
    # delivery. Never turn a requested sleep into a delivery timestamp.
    mine = stamp("idle")
    late = row["reuse_send_ns"] - row["target_ns"]
    delivery = stamp("admit") - row["reuse_send_ns"]
    extra = max(0, row["initial_ns"] - mine) + late + delivery
    require(extra + row["delay_ms"] * MS < 600 * MS, "return outside proof margin")
    return [], extra


def review(directory=HERE):
    hashes, samples, rows = {}, [], {}
    for group in ("return", "fresh", "controls"):
        batch = rows[group] = replay.records(directory, group)
        for r, point in zip(batch, schedule(group), strict=True):
            require(r["passed"] is True and r["block"] == point[0] and r["cpus"] == [0, 1],
                    "failed or misplaced run")
            key = r["policy"], r.get("kind", "plain")
            require(hashes.setdefault(key, r["sha256"]) == r["sha256"], "changed build")
            if group == "return":
                _, shifted, busy, kind = point
                require(key == ("floor", kind) and r["shifted"] is shifted and r["busy"] is busy,
                        "wrong socket schedule")
                for w, case in zip(r["waves"], capture.cases(point[0], shifted), strict=True):
                    require((w["delay_ms"], w.get("pause_ms", 0)) == case and w["passed"] is True
                            and ("events" in w) == (kind == "probe"), "wrong wave")
                    checks, _ = check_wave(w)
                    samples.extend(checks)
            elif group == "fresh":
                require((r["silent"], r["policy"]) == point[1:] and r["survivors"] == 7,
                        "wrong fresh control")
                ordered([r["oldest_ns"], r["start_ns"], r["received_ns"], r["end_ns"]])
                require(0 < r["received_ns"] - r["start_ns"] < 1000 * MS, "admission miss")
            else:
                require(key == ("floor", "plain") and (r["case"], r["load"]) == point[1:],
                        "wrong workload")
                audit(r)
    require(len(set(hashes.values())) == 3, "need three builds")
    for (mine, now, _), (_, limit) in zip(samples, thresholds(samples), strict=True):
        require(now - mine >= limit, "early selection")
    return hashes, rows, samples


if __name__ == "__main__":
    hashes, rows, samples = review()
    print(len(hashes), "binaries,", sum(len(r["waves"]) for r in rows["return"]), "waves,",
          len(samples), "timing decisions,", len(rows["fresh"]), "fresh trials,",
          len(rows["controls"]), "workload controls")
