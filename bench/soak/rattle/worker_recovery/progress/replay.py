"""Match the steady GETs by request marker. Never add unrelated percentiles."""
import argparse
import json
from pathlib import Path
from statistics import median

from ..idle_return import wake
from ..keep_one.compare import PINS
from ..pairs import plan
from ..report import read, require
from ..room.eight.refund.interval import listener
from ..room.replay import data
from .capture import ARMS
from . import overlap

HERE = Path(__file__).parent
LEGS = ("before_write", "to_dispatch", "to_send", "to_header", "to_verify")


def join(clients, servers, samples, attempt):
    begin, end = attempt["begin_ns"], attempt["end_ns"]
    expected = {f"/echo?{turn}-{lane}" for turn in range(9) for lane in range(28)}
    index = {s["marker"]: s for s in servers}
    require(len(servers) == len(index) and index.keys() == expected, "server markers")
    for s in servers:
        require(begin <= s["dispatch"] <= s["sending"] <= s["sent"] <= end, "server times")
    require(len(clients) == 180 and len(samples) == 3, "steady count")
    joined = []
    floor = begin
    for i, c in enumerate(clients):
        turn, lane = divmod(i, 20)
        period, wave = divmod(turn, 3)
        require((period, wave, lane) == (c["period"], c["wave"], c["lane"]), "client identity")
        s = index[f"/echo?{turn}-{lane}"]
        if lane == 0 and turn:
            floor = max(row["complete"] for row in joined[-20:])
        require(floor <= c["scheduled"] <= c["entered"] <= c["submitted"]
                <= c["header"] <= c["complete"] <= end, "client times")
        # Dispatch can precede write return. The client can finish reading
        # before the server samples its own clock after a successful flush.
        require(c["entered"] <= s["dispatch"] and s["sending"] <= c["header"], "causality")
        joined.append(dict(**c, **s,
                           before_write=c["entered"] - c["scheduled"],
                           to_dispatch=s["dispatch"] - c["entered"],
                           to_send=s["sending"] - s["dispatch"],
                           to_header=c["header"] - s["sending"],
                           after_return=max(0, c["header"] - s["sent"]),
                           to_verify=c["complete"] - c["header"],
                           elapsed=c["complete"] - c["entered"]))

    # Mirror bench.soak.run's floating point conversion and exact ranks.
    for period, sample in enumerate(samples):
        times = sorted(r["elapsed"] / 1e9 for r in joined if r["period"] == period)
        for key, rank in (("p50_ms", 30), ("p99_ms", 59), ("slowest_ms", 59)):
            require(round(times[rank] * 1000, 2) == sample[key], "GET " + key)
    return joined


def events(path, digest):
    with path.open() as stream:
        require(stream.readline().rstrip() == "Rattle soak SHA-256 " + digest, "trace binary")
        for line in stream:
            marker, dispatch, sending, sent = line.split()
            yield dict(marker=marker, dispatch=int(dispatch), sending=int(sending), sent=int(sent))


def verify(folder, pin=None, *, mode=None):
    previous = 0
    for pair, arm, reverse in plan(ARMS):
        path = folder / f"{pair}-{arm}"
        attempts, samples, waves = data(path)
        if pin is None:
            pin = attempts[0]["sha256"]
        metrics = listener.verify(path, pin, reverse)
        failed = any(a["misses"] or a["over_peak"] or a["quiet_over"] for a in attempts)
        require((path / "status").read_text() == f"{int(failed)}\n", "lost driver status")
        for a, result in zip(attempts, metrics, strict=True):
            require(previous < a["begin_ns"], "overlap")
            previous = a["end_ns"]
            work = a["work"]
            clients = list(read(path, work + "-client.csv"))
            servers = list(events(path / (work + "-server.txt"), pin))
            joined = join(clients, servers, [s for s in samples if s["work"] == work], a)
            stats = None
            if mode:
                stats = overlap.correlate(joined, list(read(path, work + "-windows.csv")),
                                          list(read(path, work + "-bodies.csv")), servers,
                                          [w for w in waves if w["work"] == work], a, mode=mode)
            else:
                require(not (path / (work + "-windows.csv")).exists(), "specify split driver mode")
            yield dict(pair=pair, arm=arm, metrics=result, gets=joined, split=stats)


def worst(trial):
    # The p99 rank is the maximum of 60 GETs in each period.
    return max(trial["gets"], key=lambda r: r["elapsed"])


def summarize(trials):
    for arm in ARMS:
        group = [t for t in trials if t["arm"] == arm]
        peaks = [worst(t) for t in group]
        all_gets = [r for t in group for r in t["gets"]]
        print(arm, len(group), "starts", sum(t["metrics"]["served"] for t in group), "served")
        for name in ("quiet", "peak", "cpu_us", "p99_ms"):
            print(name, median(t["metrics"][name] for t in group))
        for name in ("cold_miss", "over_plan", "over64", "errors"):
            print(name, sum(t["metrics"][name] for t in group))
        print("all GETs, median scheduled to verified ms",
              median(r["complete"] - r["scheduled"] for r in all_gets) / 1e6)
        print("over half of timed GET after send return",
              sum(2 * r["after_return"] > r["elapsed"] for r in all_gets))
        if group[0]["split"]:
            print("GETs vs upload intervals", {k: sum(t["split"][k] for t in group)
                  for k in ("before", "overlap", "gap", "after", "trigger_overlap")})
            print("complete before last body starts", sum(r["before_last"] for r in all_gets))
            print("six client uploads outstanding at write entry", sum(r["active"] == 6 for r in all_gets))
            print("median before release ms", median(r["to_release"] for r in all_gets) / 1e6)
            print("median signal to receive ms", median(r["to_receive"] for r in all_gets) / 1e6)
            print("median trigger to verified ms", median(r["from_trigger"] for r in all_gets) / 1e6)
            print("max trigger to verified ms", max(r["from_trigger"] for r in all_gets) / 1e6)
            for k in ("helper_cpu_ns", "helper_queued_ns"):
                print(k, "median per start", median(t["split"][k] for t in group))
        print("dispatch before client write return",
              sum(r["dispatch"] < r["submitted"] for r in all_gets))
        print("server send return stamp after client completion",
              sum(r["sent"] > r["complete"] for r in all_gets))
        for label, records in (("all", all_gets), ("slowest per start", peaks)):
            print(label, len(records), "median ms",
                  {k: round(median(r[k] for r in records) / 1e6, 4) for k in (*LEGS, "elapsed", "after_return")})
            print("largest timed component",
                  {leg: sum(max(LEGS[1:], key=r.get) == leg for r in records) for leg in LEGS[1:]})
    for t in trials:
        r = worst(t)
        print(t["pair"], t["arm"], t["metrics"]["work"], r["marker"],
              *(f"{r[k]/1e6:.4f}" for k in (*LEGS, "elapsed", "after_return")))


def single(path):
    with path.open() as source:
        pins = {arm: PINS[arm] for arm in ARMS} if path.resolve() == (HERE / "single.jsonl").resolve() else None
        results = list(wake.verify(map(json.loads, source), pins, ARMS))
    for arm in ARMS:
        for work in ("fixed", "get"):
            rows = [r for r in results if r["arm"] == arm and r["work"] == work]
            print(arm, work, len(rows), "wake GET median ms", median(r["get_ns"] for r in rows) / 1e6,
                  "max ms", max(r["get_ns"] for r in rows) / 1e6,
                  "quiet KiB", median(r["rss_kib"][-1] for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="*", type=Path)
    parser.add_argument("--separate", type=Path, help="also verify driver handoff and upload windows")
    parser.add_argument("--late", type=Path, help="verify release after six upload tasks start")
    parser.add_argument("--held", type=Path, help="verify six incomplete uploads across every GET")
    parser.add_argument("--single", type=Path, default=HERE / "single.jsonl")
    args = parser.parse_args()
    pin = None
    previous = 0
    modes = ("separate", "late", "held")
    archive = {(HERE / name).resolve(): name if name in modes else None
               for name in ("runs", "yielded", *modes)}
    folders = [(p.resolve(), archive.get(p.resolve())) for p in args.folder]
    folders.extend((getattr(args, name).resolve(), name) for name in modes if getattr(args, name))
    for folder, mode in folders or archive.items():
        first = data(folder / "1-ordinary")[0][0]
        pin = pin or first["sha256"]
        if folder in archive:
            require(mode == archive[folder] and pin == (HERE / "sha256").read_text().strip(), "archive")
        require(first["begin_ns"] > previous, "series overlap")
        print(folder.name)
        summarize(list(verify(folder, pin, mode=mode)))
        previous = data(folder / "4-guard")[0][-1]["end_ns"]
    single(args.single)
