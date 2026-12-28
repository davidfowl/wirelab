"""Hold the connection cap and the original split admission check fixed across hosts."""
from argparse import ArgumentParser
from contextlib import contextmanager
import gzip
from hashlib import sha256
import json
from pathlib import Path
from time import process_time_ns
from unittest.mock import patch

from bench.library import memory, process_clock
from tests.library import idle_slots as idle
from . import cutoff, public, vacancy_gate
from .. import dispatch, split
from ..gates import require

PINS = dict(blood="b58e77b178385fa3b5db0edeaec1bfddef70979ccb0ed8597f6cc7a96c4fb5a8",
            rattle="d3d748f86c82be8d515224adb4f017036ed1daa9df26884781c3c4966bf482cb",
            csharp="a1acce596429308615cbe25e99b3c562963da79ab99abd1c5f6d4fe898f14501",
            armed=vacancy_gate.ARMED_MOVE)
DOTNET = {"Http11.dll": "00d3de64cdcba57b5c43f95f79c1f220ab6f7cc0c50211e3edf7c5136d31de9e",
          "Hello.runtimeconfig.json": "61967546b0e36f19315f729893499d38533ccbdacf275af75252ba63c8a7d4e9",
          "Hello.deps.json": "2f75631d18a96d5f25ff423cbbc8e36963f8226da3f31d8e7180e0270b00a69a"}


def identify(apps):
    files = {apps[name]: pin for name, pin in PINS.items()}
    files[apps["rattle"].with_suffix(".verdict")] = PINS["rattle"]
    files.update({apps["csharp"].with_name(file): pin for file, pin in DOTNET.items()})
    require(len(files) == 8 and apps["csharp"].name == "Hello.dll", "distinct applications")
    for path, pin in files.items():
        require(sha256(path.read_bytes()).hexdigest() == pin, f"identity {path.name}")


@contextmanager
def host(app, name):
    # The C# comparison host takes PORT CAP. The other examples take
    # PORT PER_ADDRESS CAP. Never infer these options from a directory name.
    args = ["8"] if name == "csharp" else ["0", "8"]
    with patch.dict(idle.FULL, {}, clear=True), split.listener(str(app), arguments=args) as (proc, port):
        command = ["dotnet"] if name == "csharp" else []
        require(proc.args == [*command, str(app), str(port), *args], "listener inputs")
        yield proc, port


def wave(proc, port, traced, row):
    trace = row.setdefault("trace", {"measure_reuse": True}) if traced else None
    clock = process_clock(proc.pid)
    client, server = process_time_ns(), clock()
    try:
        elapsed, gap = idle.busy(port, 8, split=True, trace=trace)
        row.update(waiter_ms=elapsed * 1000, passed=elapsed < idle.LIMIT, longest_pause_ms=gap)
    finally:
        row.update(server_cpu_ms=(clock() - server) / split.MS,
                   client_cpu_ms=(process_time_ns() - client) / split.MS,
                   peak_kib=memory(proc.pid, "status", "VmHWM"))
    require(proc.poll() is None, "server exited")


def trial(app, name, traced, row):
    with host(app, name) as (proc, port):
        wave(proc, port, traced, row)


def applications(directory, rattle):
    directory = directory.resolve()
    return dict(blood=directory / "blood", rattle=rattle.resolve(),
                csharp=directory / "csharp/Hello.dll", armed=directory / "armed")


def capture(path, directory, rattle, reverse):
    apps = applications(directory, rattle)
    identify(apps)
    with public.hosts(apps["armed"], PINS["armed"]) as armed, gzip.open(path, "xt") as stream:
        for name, traced in dispatch.order(reverse, PINS):
            row = dict(name=name, sha256=PINS[name], slots=8)
            try:
                trial(armed["1"] if name == "armed" else apps[name], name, traced, row)
            except (ValueError, AssertionError, OSError, RuntimeError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            print(name, traced, row.get("failure", row.get("waiter_ms")), flush=True)
    identify(apps)


def replay(path, reverse=False):
    samples = []
    with gzip.open(path, "rt") as stream:
        for row in map(json.loads, stream):
            require("failure" not in row and row["slots"] == 8, "incomplete trial or capacity")
            if "trace" in row:
                samples.append(cutoff.inspect(row))
                print(row["name"], "first lost round", samples[-1][1])
    status = dispatch.replay(path, reverse, PINS)
    cutoff.cross_check(samples)
    return status


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("DIRECTORY", "RATTLE"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
