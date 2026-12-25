"""Check published totals and report both arms. Full client traces need run --replay."""
import json
from pathlib import Path
from statistics import median

from .run import missed, pairs, progress, validate_builds


def read(settings, rows):
    validate_builds(settings)
    groups = {}
    for (name, case, floor), row in zip(pairs(), rows, strict=True):
        if row["name"] != name or row["library"] != settings["builds"][str(floor)]["Http11.dll"]:
            raise ValueError(f"wrong launch or library at {name}")
        total = progress.SLOTS * (progress.ROUNDS + 1)
        losses = row["misses"]
        if (len(losses) != row["failed"] or len({m["index"] for m in losses}) != len(losses)
                or any(not 0 <= m["index"] < progress.SLOTS or
                       not 1 <= m["number"] <= progress.ROUNDS for m in losses)
                or sum(progress.ROUNDS - m["number"] for m in losses) != row["unattempted"]
                or row["replies"] + row["failed"] + row["unattempted"] != total):
            raise ValueError(f"missing or extra work at {name}")
        if ((row["waiter_error"] is None) != (row["waiter_ms"] is not None)
                or row["waiter_offset_ns"] < 200 * progress.MS
                or not 0 <= row["started_by_waiter"] <= progress.SLOTS
                or not row["started_by_waiter"] <= row["attempts_by_waiter"]
                <= total - progress.SLOTS - row["unattempted"]):
            raise ValueError(f"inconsistent waiter at {name}")
        missed(row)
        groups.setdefault((case, floor), []).append(row)
    return groups


def report(folder):
    settings = json.loads((folder / "builds.json").read_text())
    with (folder / "summary.jsonl").open() as file:
        groups = read(settings, map(json.loads, file))
    print("writes floor replies failed unattempted pauses>=100ms | medians per launch:",
          "pause-p99(ms) reply-p99(ms) busy-wait(ms) client(ms) server(ms) bytes peak(MiB)")
    for (case, floor), rows in groups.items():
        def mid(*keys, scale=1):
            values = rows
            for k in keys:
                values = [r[k] for r in values if r is not None]
            good = [v for v in values if v is not None]
            return round(median(good) / scale, 3) if len(good) == len(rows) else "incomplete"

        print(case, floor, *(sum(r[k] for r in rows) for k in
                            ("replies", "failed", "unattempted", "pauses_at_least_100ms")),
              mid("pause_ms", "99"), mid("reply_ms", "99"), mid("waiter_ms"),
              mid("client_cpu_ns", scale=1e6), mid("server", "cpu_ns", scale=1e6),
              mid("server", "allocated_bytes"), mid("server", "peak_rss_bytes", scale=2**20))
    arms = {f: groups["ordinary", f] + groups["active", f] for f in (100, 300)}
    for floor, rows in arms.items():
        failures = [r["name"] for r in rows if missed(r)]
        print(floor, "live failures or incomplete launches", failures)
        for key in ("fresh_ms", "fresh_eof_ms", "silent_ms"):
            values = [r["idle"][key] for r in rows if r["idle"][key] is not None]
            if values:
                print(key, len(values), "observations, min/median/max",
                      *(round(f(values), 3) for f in (min, median, max)))

    for key in ("fresh_ms", "silent_ms"):
        pairs_ms = [(a["idle"][key], b["idle"][key]) for a, b in zip(*arms.values(), strict=True)]
        if all(a is not None and b is not None for a, b in pairs_ms):
            print(key, "median paired change (300 minus 100)", round(median(b - a for a, b in pairs_ms), 3))


if __name__ == "__main__":
    report(Path(__file__).parent)
