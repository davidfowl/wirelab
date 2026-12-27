"""Identify when new readers first contributed bytes. Retain the original memory verdict."""
import argparse
from pathlib import Path
from unittest.mock import patch

from bench.soak import run
from ..process_pages import quiet
from ..report import require
from ..stage_pages import replay as prior
from .capture import HERE, PLAN

GET_BYTES = sum(len(b"GET /echo?%d HTTP/1.1\r\nHost: a\r\n\r\n" % i)
                + len(b"GET /bytes/1000000 HTTP/1.1\r\nHost: a\r\n\r\n") for i in range(run.STEADY))
CLOCKS = {"server_ns": "server_cpu_ns", "driver_ns": "driver_ns",
          "queued_ns": "queued_ns", "wall_ns": "active_ns"}


def received(tasks):
    return sum(t[0] for t in tasks)


def period(row, previous, uploads, end, settled):
    for phase, cut, served in (("uploads", uploads, 8), ("end", end, 48)):
        require((cut["period"], cut["phase"], cut["served"], cut["refused"]) ==
                (row["period"], phase, served, 8), "phase or volume")
        require(all(type(cut[k]) is int and cut[k] > 0 for k in
                    ("rss_kib", "scan_ns", "wall_ns", "driver_ns", "server_ns")), "cut fields")
        require(type(cut["queued_ns"]) is int and 0 <= cut["queued_ns"] <= cut["wall_ns"] - cut["driver_ns"],
                "queue clock")
    require(all(uploads[k] <= end[k] <= row[outer] for k, outer in CLOCKS.items()), "non-nested clocks")
    require(uploads["wall_ns"] + uploads["scan_ns"] < end["wall_ns"] and
            end["wall_ns"] + end["scan_ns"] <= row["active_ns"], "scan outside interval")
    for tasks in (uploads["tasks"], end["tasks"], settled["tasks"]):
        require(len(tasks) == run.WORKERS + 1 and all(len(t) == 3 for t in tasks), "task roster")
    before = previous or [[0, 0, 0]] * (run.WORKERS + 1)
    for tasks in (uploads["tasks"], end["tasks"], settled["tasks"]):
        require(all(type(x) is int and x >= y for a, b in zip(before, tasks, strict=True)
                    for y, x in zip(a, b, strict=True)), "task counter regression")
        before = tasks
    start = received(previous) if previous else quiet.PROBE
    require(received(uploads["tasks"]) - start == quiet.active("fixed") - GET_BYTES, "upload bytes")
    require(received(end["tasks"]) - received(uploads["tasks"]) == GET_BYTES, "GET bytes")
    polls = received(settled["tasks"]) - received(end["tasks"]) - quiet.wire(None, ["/settle"])
    quiet.polls(polls, 0, quiet.PROBE)


def classify(rows, cuts, masks, stream):
    # Match each new reader to the earliest phase showing a positive count.
    # Measure pages only at quiet, relative to the first quiet band.
    first = {}
    previous = None
    pages, times = [], []
    peak = 0
    for i, (row, settled, bands) in enumerate(zip(rows, cuts, masks, strict=True)):
        uploads, end = next(stream, None), next(stream, None)
        require(uploads and end and i == row["period"], "incomplete counters")
        period(row, previous, uploads, end, settled)
        previous = settled["tasks"]
        times.append(uploads["server_ns"])
        peak = max(peak, uploads["rss_kib"], end["rss_kib"])
        if not i:
            continue
        for phase, cut in enumerate((uploads, end, settled)):
            for j, task in enumerate(cut["tasks"]):
                if task[0] and not masks[0]["tasks"][j][0]:
                    first.setdefault(j, phase)
        fresh = [0, 0, 0]
        for j, phase in first.items():
            fresh[phase] += (bands["bands"][j] & ~masks[0]["bands"][j]).bit_count()
        require(sum(fresh) == prior.bands.delta(masks[0], bands)[2], "new reader accounting")
        pages.append(fresh)
    return times, peak, pages


def split(path, results):
    cpu = {}
    by_key = {(r["series"], r["mode"], r["build"]): r for r in results}
    for name in ("first", "review"):
        stream = iter(prior.paired.records(path / f"{name}-cuts.jsonl"))
        bands = iter(prior.paired.records(path / f"{name}-bands.jsonl"))
        for mode in prior.MODES[::-1] if name == "review" else prior.MODES:
            _, rows, cuts = prior.paired.load(path / name / mode)
            group = {}
            for n in range(0, len(rows), 3):
                key = rows[n]["build"]
                samples = [next(bands) for _ in range(3)]
                ts, peak, pages = classify(rows[n:n+3], cuts[n:n+3], samples, stream)
                group[key] = ts
                row = by_key[name, mode, key]
                row.update(cut_peak=peak, first_pages=pages, cut_over=peak > row["ceiling"])
            cpu[name, mode] = tuple(group[arm] for arm in prior.ARMS)
        require(next(stream, None) is None, "extra counters")
    prior.prove(cpu)
    return cpu


def verify(path):
    failed = 0
    for schedule in ("joint", "split"):
        root = path / schedule
        with patch.object(prior.paired.gate.cold, "PLAN", {"fixed": PLAN}):
            rows, _, full = prior.verify(root)
        heads = split(root, rows) if schedule == "split" else {}
        for key, pair in full.items():
            for label, series in (("full", pair), ("uploads", heads.get(key))):
                if series:
                    print(schedule, *key, label, "ms/upload", *(round(sum(t)/24e6, 3) for t in series),
                          "delta_ns, always higher, always lower", *prior.sensitivity(*series))
        for row in rows:
            missed = prior.paired.failed(row) or row.get("cut_over", False)
            failed += int(missed)
            print(schedule, *(row[k] for k in ("series", "mode", "build", "quiet_series", "high",
                                                "ceiling", "driver_ns", "queued_ns", "residual_kib")),
                  row.get("cut_peak"), row.get("first_pages"), "MISS" if missed else "PASS")
    print(failed, "of 16 starts missed")
    return int(failed > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    raise SystemExit(verify(parser.parse_args().folder))
