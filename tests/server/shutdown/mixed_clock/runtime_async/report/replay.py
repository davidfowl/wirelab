"""Keep the portable verdict independent of the diagnostic trace."""
import argparse
import json
import subprocess
from pathlib import Path

from .capture import MODES, PLAN, shutdown
from ..capture import MARKS
from ..replay import client_windows, failed_read, timing
from ...decision.affinity.completion.runtime.stop.replay import timeout
from ...decision.affinity.replay import hashes, schedules
from ...decision.replay import classify
from ...contended import TICK_MS
from ...load_results import common_start, exact_reads
from ...replay import BODY, SECOND, ordered, require

HERE = Path(__file__).parent
JOBS = {"blood", "rattle"}


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def publication(row, key, point):
    """An unread FIFO prefix, possibly ending inside a WriteLine."""
    before, checked, pending = point["before"][0], point["checked"], point["pending"]
    ordered(before, checked)
    prefix = 0
    for line, _ in row["lines"][int(key)-1:4]:
        writer = row["writers"][int(line[-1])-1]
        if pending > prefix:
            require(writer["printing"] <= checked, "bytes before print")
        prefix += len(line.encode("ascii")) + 1
        if writer["printed"] < before:
            # Order.lean intact, plus the lines that preceded this one.
            require(pending >= prefix, "missing completed print")
    if pending > prefix:
        require(max(w["printed"] for w in row["writers"]) <= checked, "early stop bytes")
        prefix += len(row["lines"][4][0]) + 1
    require(type(pending) is int and 0 <= pending <= prefix, "impossible occupancy")


def check_recovery(row, start):
    """Bound every recovered report by the original portable stop allowance."""
    observation = row["observation"]
    key = str(observation["writer"])
    lines = row["lines"][int(key)-1:]
    deadline = start + 2 * SECOND
    # The raw line stamp precedes the rounded value in mixed_report.
    # The portable origin precedes the diagnostic signal marker.
    require(lines[-1][1] <= deadline, "late recovery line")
    samples = []
    for index, ((_, ms), (_, stamp)) in enumerate(zip(observation["reports"], lines, strict=True)):
        following = lines[index+1][1] if index+1 < len(lines) else row["end"]
        lower = max(stamp, row["reports"][key]["after"][0]) if index == 0 else stamp
        require(type(ms) in (int, float) and 0 <= ms <= 2000, "wrong recovery times")
        samples.append((ms, lower, min(following, deadline)))
    common_start(start, start, samples)


def traced(row):
    origin = row["portable"]["2"]["origin"]
    start = round(origin * SECOND)
    ordered(row["begin"], start, row["start"], row["lines"][-1][1], row["end"])
    if row["verdict"].get("type") == "TimeoutError":
        timeout(row, start)
        ordered(row["clock"]["arm"] + SECOND - TICK_MS * 1_000_000, row["clock"]["callback"])
        require(row["lines"][2][1] < start + SECOND, "late written report")
        result = "late stop"
    else:
        result = classify(row)
        if "reports" in row.get("observation", {}):
            check_recovery(row, start)
        if result == "passed":
            exact_reads(row, row["start"], [
                (row["verdict"]["stop_ms"], row["lines"][4][1], row["reads"]["1"]["resume"])])
    schedules(row)
    require(row["points"].keys() == row["client"].keys() and
            row["portable"].keys() == row["reads"].keys(), "missing reader")
    for key, body in row["points"].items():
        read, clock = row["reads"][key], row["portable"][key]
        first, last = row["client"][key]
        resume, eof = (round(t * SECOND) for t in clock["stamps"])
        require(clock["origin"] == origin, "changed origin")
        ordered(read["resume"], first[0], resume, read["first"], read["last"], read["eof"], eof, last[0])
        size = read["bytes"]
        marks = [m for m in MARKS if m <= size]
        require(len(body) == len(marks) + 1, "missing milestone")
        previous, pending, counters = read["first"], 0, first
        for point, mark in zip(body, [*marks, None], strict=True):
            seen = point["received"]
            if mark is None:
                require(point["eof"] is True and seen == size, "bad EOF")
                ordered(previous, read["eof"], point["before"][0], point["checked"], eof)
            else:
                require(point["eof"] is False and type(seen) is int and
                        mark <= seen <= min(mark + 65535, size), "wrong milestone")
                ordered(previous, point["before"][0], point["checked"], read["eof"])
                if seen == size:
                    ordered(read["last"], point["before"][0])
                else:
                    ordered(point["checked"], read["last"])
            publication(row, key, point)
            require(point["pending"] >= pending, "pipe lost bytes")
            require(all(type(point["before"][i]) is int and counters[i] <= point["before"][i] <= last[i]
                        for i in (1, 2)), "invalid client counters")
            previous, pending, counters = point["checked"], point["pending"], point["before"]
        if key in row["reports"]:
            report = row["reports"][key]
            publication(row, key, report)
            require(report["pending"] >= pending, "lost report")
        observation = row.get("observation")
        if observation and observation["writer"] == int(key):
            elapsed = [round((stamp - origin) * 1000, 1) for stamp in clock["stamps"]]
            require(observation["eof_ms"] == elapsed[1], "changed failure time")
            if size < BODY:
                common_start(start, start, [(observation["draining_ms"], row["lines"][0][1],
                                             row["reads"]["2"]["resume"])])
                require(observation["resume_ms"] == elapsed[0] and observation["expected_bytes"] == BODY
                        and observation["draining_ms"] <= round(
                            (row["portable"]["2"]["stamps"][0] - origin) * 1000, 1), "short clock")
    return result


def missing_dump(row):
    """Retain a short third read even if the host never finished dumping clocks."""
    require(row["verdict"].get("type") == "ShortWrite" and "error" in row["verdict"]
            and "restart" not in row["verdict"] and row["observation"]["writer"] == 3
            and row["reports"].keys() == {"2"} and row["sampled"] is True
            and all(row[k].keys() == {"2", "3"} for k in ("client", "portable", "points"))
            and not {"hold", "clock", "decision", "third", "writers", "reads", "lines"} & row.keys(),
            "incomplete diagnostic")
    failed_read(row)
    start = round(row["portable"]["2"]["origin"] * SECOND)
    client_windows(row, start, ("2", "3"))
    # A late first report can precede a second failure. Neither passes.
    late = row["reports"]["2"]["after"][0] >= start + SECOND
    return "partial 3 without dump" + (" after late first report" if late else "")


def trial(row, cpus, cpu, instrumented, phase, previous, ticks, hold="none", *, server=None, boundary=False,
          retain_incomplete=False):
    jobs = JOBS if phase == "during" else set()
    if server is None:
        server = 1 - cpu  # The original series always used disjoint CPUs.
    masks = dict(client=[cpus[cpu]], server=[cpus[server]])
    masks.update(dict.fromkeys(jobs, [cpus[0]]))
    unready = (retain_incomplete and phase == "during" and instrumented and
               row["verdict"] == {"error": "waiting for ready", "type": "TimeoutError"})
    if unready:
        # No third-pause barrier. No observed placement or shutdown credit.
        require(row["end"] - row["begin"] >= shutdown.TIMEOUT * SECOND and
                all(row[k] == {} for k in ("masks", "client", "reports", "points", "portable")) and
                not {"hold", "clock", "decision", "third", "writers", "reads", "lines",
                     "observation"} & row.keys(), "invalid ready timeout")
        masks = {}
    elif boundary:
        # An exited compiler has no affinity at the pause barrier.
        for job in jobs:
            if row["masks"][job] is None:
                require(row["portable"]["2"]["before"][job] is None, "compiler returned after exit")
                masks[job] = None
    require(row["cpus"] == cpus and row["masks"] == masks and row["begin"] > previous and
            row.get("phase") == phase and row["traced"] is instrumented and row["sampled"] is True,
            "schedule or placement")
    points = [row["portable"][k] for k in sorted(row["client"])]
    for point in [row, *points]:
        require(point["before"].keys() == point["after"].keys() == jobs, "wrong compiler set")
    misses = []
    for job in sorted(jobs):
        counts = [ticks[job], row["before"][job]]
        for key, point in zip(sorted(row["client"]), points, strict=True):
            lo, hi = point["before"][job], point["after"][job]
            counts.extend((lo, hi))
            if lo is not None and lo == hi:
                misses.append(f"no {job} tick for {key}")
        ticks[job] = row["after"][job]
        counts.append(ticks[job])
        if boundary and None in counts:
            tail = counts.index(None)
            require(all(n is None for n in counts[tail:]), "compiler returned after exit")
            counts = counts[:tail]
            misses.append(f"{job} exited during stop")
        require(all(type(n) is int for n in counts) and counts == sorted(counts), "compiler clock")
    observed = row
    if boundary and None in row["after"].values():
        # exact_reads requires uninterrupted compiler clocks. Check the
        # portable timeline separately. The loop above checked every
        # available counter and recorded the exit as a load miss.
        isolated = {k: dict(v, before={}, after={}) if k != "1" else v
                    for k, v in row["portable"].items()}
        observed = dict(row, before={}, after={}, portable=isolated)
    if unready:
        return "ready timeout, no stop", misses
    if instrumented and retain_incomplete and "clock" not in row:
        require(phase == "during" and hold == "none", "lost control trace")
        result = missing_dump(observed)
    elif instrumented:
        require(row["hold"] == hold and "third" in row and row["clock"]["frequency"] == SECOND,
                "wrong diagnostic")
        result = traced(observed)
    else:
        require("decision" not in row and "hold" not in row, "traced control")
        timing(observed)
        result = row["verdict"].get("error", "passed")
    return result, misses


def episode(data, *, plan=None, allow_exit=False, retain_incomplete=False):
    if plan is None:
        plan = [(phase, cpu, 1 - cpu, traced) for phase, cpu, traced in PLAN]
    *rows, summary, final = data
    require(len(rows) == len(plan) and summary["exits"] == dict.fromkeys(JOBS, 0)
            and summary["ticks"] > 0, "incomplete episode")
    hashes(summary["outputs"], JOBS)
    plain, diagnostic = final["hosts"]
    for host in (plain, diagnostic):
        hashes(host, {"checks", "library"})
    require(plain == summary["binaries"] and plain != diagnostic, "host identity")
    cpus = rows[0]["cpus"]
    require(len(cpus) == 2 and 0 <= cpus[0] < cpus[1], "CPU pair")
    previous, ticks, misses = 0, dict.fromkeys(JOBS, 0), []
    for i, (row, (phase, cpu, server, instrumented)) in enumerate(zip(rows, plan, strict=True), 1):
        require(row["binaries"] == plain and row["host"] == final["hosts"][instrumented], "host changed")
        boundary = allow_exit and phase == "during" and (i == len(plan) or plan[i][0] != "during")
        result, gaps = trial(row, cpus, cpu, instrumented, phase, previous, ticks,
                             server=server, boundary=boundary, retain_incomplete=retain_incomplete)
        previous = row["end"]
        if result != "passed":
            misses.append((i, result))
        misses.extend((i, gap) for gap in gaps)
    return misses


def separate(rows, pins, modes=(), isolated=()):
    cpus = rows[0]["cpus"]
    previous = 0
    for row, case in zip(rows, modes or isolated, strict=True):
        _, cpu, instrumented = PLAN[case-1] if isolated else (None, 0, True)
        require(row["binaries"] == pins[instrumented], "different adapter")
        if isolated:
            require(row["trial"] == case, "wrong repeat")
        hold = "none" if isolated else case
        result, _ = trial(row, cpus, cpu, instrumented, None, previous, {}, hold)
        require(result == ("passed" if isolated else hold), "unexpected repeat result")
        previous = row["end"]


def check_lean(rows):
    args, expected = [], []
    for row in rows:
        if not row["traced"]:
            continue
        writer = row["writers"][1]
        line = next(text for text, _ in row["lines"][1:4] if text.endswith(" 2"))
        for point in [*row["points"]["2"], row["reports"]["2"]]:
            fields = writer["written"], writer["printed"], point["before"][0], point["pending"]
            args.append(",".join(map(str, fields)))
            expected.append(str(len(line.encode("ascii")) + 1))
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE / "Order.lean", *args], text=True, stderr=subprocess.STDOUT, timeout=60)
    require(output.splitlines() == expected, "Lean line sizes")
    return len(args)


def repeats(folder, pins):
    all_rows = []
    for controls, alone, modes, isolated in (
        ("controls", "alone", MODES, (10, 11)),
        ("review", "review-alone", MODES[::-1], (11, 10)),
    ):
        forced = records(folder / (controls + ".jsonl"))
        ordinary = records(folder / (alone + ".jsonl"))
        separate(forced, pins, modes=modes)
        separate(ordinary, pins, isolated=isolated)
        all_rows.extend(forced + ordinary)
    return all_rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    folder = parser.parse_args().folder
    data = records(folder / "pair.jsonl")
    misses = episode(data)
    pins = data[-1]["hosts"]
    print("Lean samples", check_lean(data[:-2] + repeats(folder, pins)))
    for index, row in enumerate(data[:-2], 1):
        for key, (a, b) in row["client"].items():
            origin = round(row["portable"][key]["origin"] * SECOND)
            check = row.get("decision" if key == "2" else "third", {}).get("checked")
            print(index, key, "cpu_ms", (b[1]-a[1])/1e6, "wait_ms", (b[2]-a[2])/1e6,
                  "check_ms", (check-origin)/1e6 if check else None,
                  "occupancy", [point["pending"] for point in row["points"][key]])
    print("misses", misses)
    raise SystemExit(int(bool(misses)))
