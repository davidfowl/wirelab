"""Recompute progress clocks, cold and full growth and the original peak plan."""
from pathlib import Path
import sys

from bench.soak import run
from ..long_run import replay
from ..report import read, require
from ..resident.measure import WAVES
from .measure import SCHEDULE

HERE = Path(__file__).parent


def clients(wave):
    budget = wave["elapsed_ns"] - wave["grant_ns"]
    first, last = wave["first_upload_ns"], wave["last_upload_ns"]
    require(0 < wave["grant_ns"] and 0 < first <= last <= budget, "upload order")
    fields = {k for k in wave if k.startswith(("wait_", "exchange_"))}
    require(fields == {f"{k}_{i}" for k in ("wait", "exchange") for i in range(run.STEADY)},
            "missing or extra client")
    for i in range(run.STEADY):
        wait, exchange = wave[f"wait_{i}"], wave[f"exchange_{i}"]
        require(wait >= 0 and exchange > 0 and wait + exchange <= budget, "GET outside wave")
        yield wait, exchange, wait + exchange


def clocks(sample, waves):
    data = [item for wave in waves for item in clients(wave)]
    exchanges = sorted(row[1] / 1e9 for row in data)
    count = run.STEADY * WAVES
    require(len(exchanges) == count, "period length")
    for key, rank in (("p50_ms", count // 2), ("p99_ms", count * 99 // 100), ("slowest_ms", -1)):
        require(sample[key] == round(exchanges[rank] * 1000, 2), "reported GET latency")
    return data


def slow_period(data):
    # The original limit is for the exchange only. Do not round to ms
    # first. The difference can be as small as one nanosecond.
    return max(exchange for _, exchange, _ in data) > run.SLOWEST * 10**9


def check(attempts, samples, waves, *, lean=False):
    trials = replay.verify(attempts, samples, waves, schedule=SCHEDULE)
    if lean:
        replay.check_lean(samples, trials)
    periods = replay.PLAN[SCHEDULE[0][0]][1]
    for index, trial in enumerate(trials):
        times = []
        before_first = before_last = slow = 0
        for i in range(index * periods, (index + 1) * periods):
            group = waves[i * WAVES:(i + 1) * WAVES]
            data = clocks(samples[i], group)
            times.extend(data)
            slow += slow_period(data)
            for wave in group:
                for wait, _, end in clients(wave):
                    before_first += wait < wave["first_upload_ns"]
                    before_last += end < wave["last_upload_ns"]
        highest = max(row[k] for row in samples[index * periods:(index + 1) * periods]
                      for k in ("before_settle_kib", "quiet_kib", "peak_kib"))
        other = trial["growth_miss"] + int(highest > trial["ceiling_kib"])
        require(slow + other <= trial["misses"], "unreported slow GET")
        # Both intervals must come from the same GET at the tail.
        wait, exchange, scheduled = max(times, key=lambda t: t[2])
        trial.update(gets=len(times), started_before_first=before_first, finished_before_last=before_last,
                     wait_longer=sum(wait > exchange for wait, exchange, _ in times),
                     tail_wait_ms=round(wait / 1e6, 3), tail_exchange_ms=round(exchange / 1e6, 3),
                     tail_ms=round(scheduled / 1e6, 3),
                     p99_scheduled_ms=round(sorted(t[2] for t in times)[len(times) * 99 // 100] / 1e6, 3))
    return trials


def load(folder):
    return [list(read(folder, name)) for name in ("attempts.csv", "samples.csv", "waves.csv")]


if __name__ == "__main__":
    results = check(*load(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE), lean=True)
    print(*results[0])
    for trial in results:
        print(*trial.values())
    print("Starts with a miss", sum(t["release_miss"] for t in results), "of", len(results))
