"""Check saved client timings and counts, then check necessary bounds in Lean."""
from pathlib import Path
import subprocess
import sys

from .....clock.replay import ordered, require
from ....gap.identity import cost
from ...replay import check_run, read
from ...run import passed
from .. import controls
from .run import CAPACITY, CASES, CYCLES, DRAIN, MS, ORDER, WINDOW, rest

HERE = Path(__file__).parent


def wave(w, point, single):
    arrivals, d, delay = point
    require((len(w["stamps"]), w["departures"], w["delay"]) == point, "wrong load")
    stamps = w["stamps"]
    last_send = stamps[-1][1] if arrivals else 0
    last_reply = max((end for _, _, end in stamps), default=0)
    ordered([x for begin, sent, _ in stamps for x in (begin, sent)])
    for begin, sent, end in stamps:
        ordered([begin, sent, last_send, end])
        require(end - begin < WINDOW, "admission deadline")
    departure = w["departure"]
    require((departure is not None) == bool(d), "missing or unexpected departure")
    if d:
        first, last = departure
        ordered([last_send + delay * MS, first, last])
        require(all(end <= first or end >= last for _, _, end in stamps), "overlapping client operations")
    ordered([max(last_reply, departure[1] if d else 0) + DRAIN * MS, w["scan"], w["end"]])
    closed = w["closed"]
    require(sorted(set(closed)) == closed and all(0 <= i < CAPACITY - d for i in closed),
            "departure counted as retirement")
    require(w["reused"] == CAPACITY - d - len(closed) + arrivals, "missing survivor or arrival")
    require(w["extra"] >= 0 and w["reused"] + w["extra"] == CAPACITY, "room not restored")
    # A departure can safely be classified as late only after every
    # submitted request has a verified reply on its own connection.
    late = not d or last_reply < departure[0]
    return arrivals, d, len(closed), w["extra"], int(single), int(late)


def lean(points):
    subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "Churn.lean",
                    *(str(n) for point in points for n in point)], capture_output=True, check=True)


def check_build(row, name, hashes):
    digest = row["sha256"]
    require(row["policy"] == name and len(bytes.fromhex(digest)) == 32
            and hashes.setdefault(name, digest) == digest, "changed build or order")


def steady(row):
    require(row["error"] == cost.verdict(row), "wrong crowded verdict")
    require(len(row["done"]) == cost.CLIENTS and min(row["done"]) > 0, "missing client")
    require(row["admission"]["count"] + row["reply"]["count"] == sum(row["done"]), "reply total")
    require(row["admission"]["count"] + row["lost_new"] == cost.CLIENTS + row["reconnects"],
            "missing first request")
    require(row["reconnects"] == row["announced"] - row["last_announced"]
            + row["lost"] + row["lost_new"] + row["noticed"], "missing reconnect")
    for kind in ("admission", "reply"):
        require(0 < row[kind]["p99_ms"] <= row[kind]["max_ms"], "percentile")
    require(all(row[key] > 0 for key in ("before_kib", "after_kib", "peak_kib", "elapsed_ns",
                                         "client_ns", "server_ns")), "missing crowded cost")


def series(path, builds, vary):
    rows = read(path / ("vary.jsonl" if vary else "traffic.jsonl"))
    points = []
    for i, (row, name) in enumerate(zip(rows, ORDER, strict=True)):
        check_build(row, name, builds)
        require(row["block"] == i // 2, "wrong block")
        require(len(row["pss_kib"]) == CYCLES + 1 and min(row["pss_kib"]) > 0 and row["peak_kib"] > 0
                and min(row["pid_cpu_ns"], row["client_ns"]) > 0, "missing resource measurement")
        end = 0
        for j, (w, point) in enumerate(zip(row["waves"], CASES * CYCLES, strict=True)):
            pause = rest(j // len(CASES), vary)
            require(w["start"] >= end + pause * MS, "missing idle period")
            points.append(wave(w, point, name == "wide"))
            end = w["start"] + w["end"]
        require(row["elapsed_ns"] >= end, "elapsed clock")
    require(len(set(builds.values())) == 2, "need distinct binaries")
    return rows, points


def review(path):
    builds = {}
    fixed, first = series(path, builds, False)
    varied, second = series(path, builds, True)
    lean(first + second)
    small = read(path / "controls.jsonl")
    for row, point in zip(small, controls.schedule("wide"), strict=True):
        check_run(row, point, builds)
    crowded = read(path / "steady.jsonl")
    for i, (row, name) in enumerate(zip(crowded, ORDER, strict=True)):
        check_build(row, name, builds)
        require(row["seed"] == i // 2 + 1, "wrong pauses")
        steady(row)
    return fixed + varied, small, crowded


def report(rows, small, crowded):
    for i, row in enumerate(rows):
        waves = row["waves"]
        waits = [end - begin for w in waves for begin, _, end in w["stamps"]]
        late = [w["departure"][0] - w["stamps"][-1][1] - w["delay"] * MS
                for w in waves if w["departure"]]
        checked = sum(w["reused"] + w["extra"] + len(w["stamps"]) for w in waves)
        print("fixed" if i < len(ORDER) else "varied", row["block"], row["policy"], "closed", sum(len(w["closed"]) for w in waves),
              "extra", sum(w["extra"] for w in waves), "reused", sum(w["reused"] for w in waves),
              "worst arrival / departure lag ms", round(max(waits)/MS, 2), round(max(late)/MS, 2),
              "CPU µs/GET", round(row["pid_cpu_ns"]/checked/1000, 2),
              "PSS KiB", min(row["pss_kib"]), max(row["pss_kib"]))
    print("controls failing", [r["case"] for r in small if not passed(r["case"], r)])
    for r in crowded:
        n = sum(r["done"])
        print(r["seed"], r["policy"], n, "replies, CPU µs/GET", round(r["server_ns"]/n/1000, 2),
              "p99 ms new/reuse", r["admission"]["p99_ms"], r["reply"]["p99_ms"],
              "lost reused/new/EOF", r["lost"], r["lost_new"], r["noticed"], r["error"])


if __name__ == "__main__":
    report(*review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
