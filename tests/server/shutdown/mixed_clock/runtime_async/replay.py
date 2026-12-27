"""Audit paired read samples without turning an incomplete episode green."""
import argparse
from collections import Counter
from itertools import pairwise
import json
from pathlib import Path
import re

from ..decision.affinity.replay import hashes
from ..load_results import exact_reads
from ..replay import BODY, MISMATCH, SECOND, ordered, require
from .capture import MARKS, PLAN


def bounds(points):
    """First unread byte, assuming no intervening reads. See Visibility.lean."""
    return (max((p["before"][0] for p in points if not p["pending"]), default=None),
            min((p["checked"] for p in points if p["pending"]), default=None))


def window(row, key, samples):
    first, last = row["client"][key]
    clock = row["portable"][key]
    require(clock["origin"] == row["portable"]["2"]["origin"], "different origin")
    resume, eof = (round(t * SECOND) for t in clock["stamps"])
    ordered(first[0], resume, eof, last[0])
    report = row["reports"].get(key)
    length = BODY
    size = None
    limit = 10  # Only the expected written line in a successful window.
    failure = (row["verdict"].get("type")
               if row.get("observation", {}).get("writer") == int(key) else None)
    if failure == "ShortWrite":
        length = row["observation"]["received_bytes"]
        # Two interruption lines and the stop line could fit. There was
        # no corresponding control read, so never infer a line identity.
        limit = len(b"interrupted 1\ninterrupted 3\nstopped TimedOut 0\n")
    else:
        line = "written " + key
        if failure == "WriterMismatch":
            line = row["observation"]["reports"][0][0]
            limit = sum(len(text) + 1 for text, _ in row["observation"]["reports"])
        require(report["line"] == line, "different report")
        size = len(line.encode("ascii")) + 1
    if (key == "2" and row["sampled"] and row["verdict"].get("type") == "ShortWrite"
            and row["observation"]["writer"] == 3):
        # Only "written 2\n" is consumed before the first reader 3 sample.
        # Every other pending byte must still be there, even if more arrive.
        later = row["points"]["3"]
        require(later and type(later[0]["pending"]) is int, "missing next occupancy")
        limit += later[0]["pending"]
    body = row["points"].get(key, [])
    if row["sampled"]:
        marks = [mark for mark in MARKS if mark <= length]
        require(len(body) == len(marks) + 1, "missing milestone")
        for point, mark in zip(body[:-1], marks, strict=True):
            count = point["received"]
            require(point["eof"] is False and type(count) is int and
                    mark <= count <= min(mark + 65535, length), "wrong body position")
        require(body[-1]["received"] == length and body[-1]["eof"] is True, "missing EOF")
    samples.append(first)
    previous, pending = resume, 0
    points = list(body)
    if report is not None:
        points.append(report)
    for point in points:
        if point is report:
            ordered(previous, eof, last[0])
            samples.append(last)
            previous = last[0]
        ordered(previous, point["before"][0], point["checked"])
        previous = point["checked"]
        samples.append(point["before"])
        n = point["pending"]
        require(type(n) is int and pending <= n <= limit, "invalid occupancy")
        pending = n
    if report is None:
        ordered(previous, eof, last[0])
        samples.append(last)
    else:
        samples.append(report["after"])
        ordered(previous, report["after"][0])
    lo, hi = bounds(points)
    full = next((p["received"] for p in body
                 if size is not None and p["pending"] >= size and not p["eof"]), None)
    return dict(lower=lo, upper=hi, unread=None if full is None else BODY - full,
                cpu=last[1] - first[1], wait=last[2] - first[2])


def first_outcome(lines):
    """Recover writer 2's reported result only from a complete #235 tail."""
    # Both outcomes can follow a full body, EOF and interrupted 3.
    require(len(lines) == 4 and lines[0] == "interrupted 3" and
            lines[-1] == "stopped TimedOut 0" and "interrupted 1" in lines[1:3],
            "incomplete or different first mismatch")
    second = lines[2] if lines[1] == "interrupted 1" else lines[1]
    require(second in ("written 2", "interrupted 2"), "missing writer 2 in first mismatch")
    return second.split()[0]


def failed_read(row):
    verdict, observation = row["verdict"], row["observation"]
    writer = observation["writer"]
    require(writer == 3 or (writer == 2 and verdict["type"] == "WriterMismatch"),
            "wrong failed writer")
    clock = row["portable"][str(writer)]
    origin = clock["origin"]
    resume, eof = (round((stamp - origin) * 1000, 1) for stamp in clock["stamps"])
    require(observation["grace_ms"] == 1000
            and observation["eof_ms"] == eof, "wrong failure clock")
    count = observation["received_bytes"]
    if verdict["type"] == "ShortWrite":
        first_resume = round((row["portable"]["2"]["stamps"][0] - origin) * 1000, 1)
        require(0 <= observation["draining_ms"] <= first_resume <= resume, "draining after first read")
        require(0 < count < BODY and observation["expected_bytes"] == BODY and
                observation["resume_ms"] == resume and
                verdict["error"] == f"graceful write length expected {BODY}, got {count}", "wrong short write")
    else:
        lines, times = zip(*observation["reports"])
        if writer == 2:
            require(count == BODY and verdict["error"] == MISMATCH, "different first mismatch")
            first_outcome(lines)
        else:
            # A full third body can still have a cancelled final check (#235).
            require(count == BODY and len(lines) == 3 and lines[0] == "interrupted 1"
                    and lines[1] in ("written 3", "interrupted 3") and lines[2] == "stopped TimedOut 0"
                    and verdict["error"] == "host control expected b'written 3', got b'interrupted 1'",
                    "different mismatch")
        after = row["reports"][str(writer)]["after"][0]
        require(all(a <= b for a, b in pairwise((eof, *times, 2000))) and
                round(origin * SECOND) + times[0] * 1e6 + 50001 >= after and
                round(origin * SECOND) + times[-1] * 1e6 - 50001 <= row["end"], "wrong recovery times")


LATE_READS = "readable peers did not finish during grace"


def client_windows(row, start, readers):
    samples = []
    windows = {key: window(row, key, samples) for key in readers}
    ordered(row["begin"], start, *(s[0] for s in samples), row["end"])
    for i in (1, 2):
        values = [s[i] for s in samples]
        require(all(type(v) is int and v >= 0 for v in values) and values == sorted(values),
                "invalid scheduler counters")
    require(sum(samples[-1][i] - samples[0][i] for i in (1, 2)) <= row["end"] - row["begin"],
            "impossible scheduler charges")
    return samples, windows


def timing(row):
    clocks = row["portable"]
    verdict = row["verdict"]
    start = round(clocks["2"]["origin"] * SECOND)
    kind = verdict.get("type")
    late_reads = kind == "TimeoutError" and verdict.get("error") == LATE_READS
    first_mismatch = kind == "WriterMismatch" and row["observation"]["writer"] == 2
    readers = ("2",) if first_mismatch else ("2", "3")
    reports = {"2"} if kind == "ShortWrite" else set(readers)
    require(row["traced"] is False and row["client"].keys() == set(readers)
            and row["reports"].keys() == reports,
            "wrong reader set")
    require(row["points"].keys() == (set(readers) if row["sampled"] else set()), "wrong sample set")
    if "error" in verdict and kind in ("ShortWrite", "WriterMismatch"):
        require(clocks.keys() == set(readers) and "restart" not in verdict, "continued after failed read")
        failed_read(row)
    elif late_reads:
        # conformance/shutdown.py checks the common deadline only after
        # both reports. Neither the paused reader nor restart ran here.
        require(clocks.keys() == {"2", "3"} and "observation" not in row
                and verdict.keys() == {"error", "type"}, "continued after grace failure")
    elif "error" in verdict:
        # The observed late wakeup was after both reads but before the
        # paused writer or restart. Other failures require separate review.
        match = re.fullmatch(
            r"inconclusive: observer resumed (\d+\.\d) ms after the deadline during grace deadline "
            r"\(host, waited (\d+\.\d) ms of (\d+\.\d) ms, (\d+\.\d) ms since origin\)", verdict["error"])
        require(verdict["type"] == "TimeoutError" and match and clocks.keys() == {"2", "3"},
                "unclassified portable failure")
        delay, waited, requested, elapsed = map(float, match.groups())
        require(abs(elapsed - delay - 1000) < .11 and waited >= requested and
                elapsed <= (row["end"] - start) / 1e6 + .05, "inconsistent late wakeup")
    else:
        require(kind is None and "observation" not in row and verdict["restart"] is True
                and 950 <= verdict["stop_ms"] <= 2000, "failed stop")
        partial, two, three = verdict["bodyBytes"]
        require(0 < partial < BODY and two == three == BODY, "wrong delivery")
        exact_reads(row, row["client"]["2"][0][0], [])
    samples, windows = client_windows(row, start, readers)
    # A first mismatch is already a failed stop. Preserve a late report as
    # evidence without awarding credit for progress.
    if late_reads:
        # Insufficient evidence if the clock crossed the limit only
        # after the last sample. Never classify that as a passing stop.
        require(start + SECOND <= samples[-1][0], "no late report observed")
    elif not first_mismatch:
        require(row["reports"]["2"]["after"][0] < start + SECOND, "late first report")
    if not late_reads and kind not in ("ShortWrite", "WriterMismatch"):
        require(samples[-1][0] < start + SECOND, "late reports")
    return windows


def replay(records):
    *rows, summary = records
    jobs = {"rattle", "blood"}
    require(summary["exits"] == dict.fromkeys(jobs, 0) and summary["ticks"] > 0, "build incomplete")
    hashes(summary["outputs"], jobs)
    hashes(summary["binaries"], {"checks", "library"})
    require(len(rows) == len(PLAN), "incomplete episode")
    cpus = rows[0]["cpus"]
    require(len(cpus) == 2 and 0 <= cpus[0] < cpus[1], "invalid placement")
    end, ticks, results, misses = 0, dict.fromkeys(jobs, 0), [], []
    for index, (row, (phase, cpu, sampled)) in enumerate(zip(rows, PLAN, strict=True), 1):
        active = jobs if phase == "during" else set()
        masks = dict(client=[cpus[cpu]], server=[cpus[1-cpu]])
        masks.update(dict.fromkeys(active, [cpus[0]]))
        require(row["phase"] == phase and row["sampled"] is sampled and row["cpus"] == cpus and
                row["masks"] == masks and row["begin"] > end, "wrong schedule")
        end = row["end"]
        require(row["binaries"] == summary["binaries"], "changed host")
        windows = timing(row)
        results.append(windows)
        if "error" in row["verdict"]:
            misses.append((index, row["verdict"]["error"]))
        for point in (row, *(row["portable"][key] for key in windows)):
            require(point["before"].keys() == point["after"].keys() == active, "wrong build conditions")
        for job in sorted(active):
            counts = [ticks[job], row["before"][job]]
            for key in windows:
                clock = row["portable"][key]
                lo, hi = clock["before"][job], clock["after"][job]
                counts.extend((lo, hi))
                if lo == hi:
                    misses.append((index, f"no {job} tick for reader {key}"))
            ticks[job] = row["after"][job]
            counts.append(ticks[job])
            require(all(type(t) is int for t in counts) and counts == sorted(counts),
                    "invalid build counters")
    return results, misses


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    records = list(map(json.loads, args.record.read_text().splitlines()))
    results, misses = replay(records)
    for index, pair in enumerate(results, 1):
        print(index, json.dumps(pair))
    print("Unread bytes at first full pre-EOF sample:",
          Counter(w["unread"] for r, pair in zip(records, results) if r["sampled"] for w in pair.values()))
    for index, reason in misses:
        print(index, reason)
    raise SystemExit(int(bool(misses)))
