"""Read complete /control/links trials written by bench.library."""
import csv
from math import isfinite
from pathlib import Path


COLUMNS = (
    "server", "trial", "lanes", "warmup", "requests", "wall_ns", "cpu_ns",
    "cpu_us_per_request", "cpu_pct_one_core", "idle_kib", "warm_kib", "end_kib",
    "peak_kib", "hwm_kib", "rps", "p50_us", "p99_us",
)
LEGACY = tuple(key for key in COLUMNS if key != "lanes")
DECIMALS = {"cpu_us_per_request", "cpu_pct_one_core", "p50_us", "p99_us"}
PER_CONNECTION = 64


def sample(header, fields):
    if len(fields) != len(header):
        raise ValueError("wrong number of columns")
    row = {"lanes": 1}
    for key, text in zip(header[1:], fields[1:]):
        value = float(text) if key in DECIMALS else int(text)
        if not isfinite(value) or value <= 0:
            raise ValueError(f"invalid {key}")
        row[key] = value

    # Replay bench.library.measure's arithmetic and its rounding order.
    n, wall, cpu = row["requests"], row["wall_ns"], row["cpu_ns"]
    derived = {
        "cpu_us_per_request": round(cpu / n / 1000, 3),
        "cpu_pct_one_core": round(100 * cpu / wall, 2),
        "rps": round(n * 1e9 / wall),
        "peak_kib": max(row[k] for k in ("idle_kib", "warm_kib", "end_kib", "hwm_kib")),
    }
    for key, expected in derived.items():
        if row[key] != expected:
            raise ValueError(f"inconsistent {key}")
    if not row["p50_us"] <= row["p99_us"] <= wall / 1000:
        raise ValueError("latency quantiles out of order or outside the trial")
    # Each lane observes disjoint request intervals. Nearest-rank p50
    # bounds ranks i..j-1 from below, and p99 bounds the last n-j+1.
    i, j = (n + 1) // 2, (99 * n + 99) // 100
    low = (j - i) * round(row["p50_us"] * 1000) + (n - j + 1) * round(row["p99_us"] * 1000)
    if low > wall * row["lanes"]:
        raise ValueError("latency quantiles require more time than the lanes had")
    return row


def read(path: Path, servers: list[str], lanes: int, trials: int, warmup: int,
         requests: int) -> dict[str, list[dict[str, int | float]]]:
    """Servers are in first-trial order. Warmup and requests count requests."""
    if (not servers or any(not isinstance(s, str) or not s.strip() for s in servers)
            or len(set(servers)) != len(servers)):
        raise ValueError("expected distinct server names")
    if (any(type(n) is not int or n <= 0 for n in (lanes, trials, warmup, requests))
            or lanes not in (1, 4) or warmup % (PER_CONNECTION * lanes)
            or requests % (PER_CONNECTION * lanes)):
        raise ValueError("invalid trial dimensions")

    result = {name: [] for name in servers}
    with path.open(newline="", encoding="utf-8") as file:
        rows = csv.reader(file, strict=True)
        try:
            header = tuple(next(rows, ()))
            if header not in (COLUMNS, LEGACY):
                raise ValueError("unexpected /control/links header")
            # Each trial starts one server later. Matching every position also
            # rules out a missing trial being replaced by a duplicate.
            for trial in range(1, trials + 1):
                first = (trial - 1) % len(servers)
                for server in servers[first:] + servers[:first]:
                    fields = next(rows, None)
                    if not fields or fields[0] != server:
                        raise ValueError(f"expected {server} in trial {trial}")
                    row = sample(header, fields)
                    if (row["trial"], row["lanes"], row["warmup"], row["requests"]) != (
                            trial, lanes, warmup, requests):
                        raise ValueError(f"wrong dimensions for {server} trial {trial}")
                    result[server].append(row)
            if next(rows, None) is not None:
                raise ValueError("extra trial data")
        except (ValueError, OverflowError, csv.Error) as error:
            raise ValueError(f"{path}:{rows.line_num}: {error}") from error
    return result
