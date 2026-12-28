"""Repeat the unchanged traced admission check once in the same server."""
from argparse import ArgumentParser
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess
from time import monotonic_ns, sleep

from bench.library import memory
from . import cutoff, eight_split as eight
from .. import dispatch
from ..gates import require

GAP = 300_000_000


def drained(states):
    require(states.get("0A") == 1 and set(states) <= {"0A", "06"}, "not drained")


def snapshot(proc, port):
    states = Counter()
    for table in ("tcp", "tcp6"):
        path = Path(f"/proc/{proc.pid}/net/{table}")
        for line in path.read_text().splitlines()[1:]:
            fields = line.split()
            if int(fields[1].split(":")[1], 16) == port:
                states[fields[3]] += 1
    return dict(at=monotonic_ns(), states=states, rss_kib=memory(proc.pid, "status", "VmRSS"))


def pair(app, record):
    with eight.host(app, record["name"]) as (proc, port):
        record["boundaries"] = [snapshot(proc, port)]
        for _ in range(2):
            drained(record["boundaries"][-1]["states"])
            wave = dict(begin=monotonic_ns())
            record["waves"].append(wave)
            eight.wave(proc, port, True, wave)
            wave["end"] = monotonic_ns()
            sleep(GAP / 1e9)
            record["boundaries"].append(snapshot(proc, port))
        drained(record["boundaries"][-1]["states"])
        require(proc.poll() is None, "server exited")


def order(reverse):
    return list(eight.PINS)[::-1] if reverse else list(eight.PINS)


def capture(path, directory, rattle, reverse):
    apps = eight.applications(directory, rattle)
    eight.identify(apps)
    with eight.public.hosts(apps["armed"], eight.PINS["armed"]) as armed, gzip.open(path, "xt") as stream:
        for name in order(reverse):
            record = dict(name=name, sha256=eight.PINS[name], slots=8, waves=[])
            try:
                pair(armed["1"] if name == "armed" else apps[name], record)
            except (ValueError, AssertionError, OSError, RuntimeError) as error:
                record["failure"] = repr(error)
            print(json.dumps(record), file=stream, flush=True)
            print(name, record.get("failure", [wave.get("waiter_ms") for wave in record["waves"]]), flush=True)
    eight.identify(apps)


def inspect(record, name):
    require("failure" not in record and record["name"] == name and record["sha256"] == eight.PINS[name]
            and record["slots"] == 8 and eight.idle.LIMIT * 1e9 == dispatch.LIMIT, "application or capacity")
    bounds, waves = record["boundaries"], record["waves"]
    require(len(bounds) == 3 and len(waves) == 2, "missing wave or snapshot")
    for boundary in bounds:
        drained(boundary["states"])
        require(boundary["rss_kib"] > 0, "RSS")
    result = []
    for i, wave in enumerate(waves):
        require(min(wave[k] for k in ("server_cpu_ms", "client_cpu_ms", "peak_kib")) > 0, "measurements")
        start, end = wave["begin"], wave["end"]
        require(bounds[i]["at"] <= start < end <= bounds[i + 1]["at"] - GAP, "boundary")
        trace = wave["trace"]
        require(start <= trace["waiter"]["start"] <= trace["waiter"]["received"] <= end and
                all(start <= c["sends"][0] <= c["sleep"][-1][1] <= end for c in trace["clients"]),
                "trace outside wave")
        result.append((cutoff.inspect(wave), dispatch.path(trace)))
    return result


def replay(path, reverse=False):
    inputs, samples = [], []
    failed = False
    with gzip.open(path, "rt") as stream:
        for record, name in zip(map(json.loads, stream), order(reverse), strict=True):
            for wave, (sample, times) in zip(record["waves"], inspect(record, name), strict=True):
                samples.append(sample)
                inputs.append(",".join(map(str, times.values())))
                print(name, wave["waiter_ms"], "first lost round", sample[1])
                failed |= not wave["passed"]
    cutoff.cross_check(samples)
    subprocess.run(["lean", "-DwarningAsError=true", "--run", Path(dispatch.__file__).with_name("Dispatch.lean"),
                    *inputs], check=True)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("DIRECTORY", "RATTLE"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
