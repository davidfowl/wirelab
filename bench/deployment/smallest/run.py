"""How little memory can the C# server hold? One server process at a time, checked GETs.

Usage: python -m bench.deployment.smallest.run BUILD [--rounds 5] [--case ...] [--arm ...] > new.csv
BUILD holds jit/, aot-server/, aot-work/, nginx, origin and load. See README.md.
"""
import argparse
import csv
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

from bench.library import memory, process_clock
from bench.scale.run import command, processes, store
from comparison.boundary.run import PORTS, TIMEOUT, nginx_command
from tests.interop import server

# Reply bytes, open connections, warmup and measured GETs. Four in flight.
CASES = {"4 open": (3, 4, 150_000, 40_000), "1000 open": (3, 1_000, 150_000, 40_000), "64 KiB": (65_536, 4, 30_000, 20_000)}
SMALL = {"DOTNET_GCgen0size": "0x100000"}
# Folder of the build, then what an application would set.
CSHARP = {
    "C# shipped": ("jit", {}),
    "C# shipped again": ("jit", {}),
    "JIT, small gen0": ("jit", {"DOTNET_gcServer": "0", **SMALL}),
    "AOT, server GC": ("aot-server", {"DOTNET_gcServer": "1"}),
    "AOT, workstation GC": ("aot-work", {"DOTNET_gcServer": "0"}),
    "AOT, small gen0": ("aot-work", {"DOTNET_gcServer": "0", **SMALL}),
    "AOT, small gen0, no GC thread": ("aot-work", {"DOTNET_gcServer": "0", "DOTNET_gcConcurrent": "0", **SMALL}),
}
OTHERS = ("nginx", "nginx x4", "Go")
KINDS = ("Pss", "Pss_Anon", "Pss_File")


def launch(arm, build, work, connections):
    """The command, its port and its extra environment."""
    if arm in CSHARP:
        folder, extra = CSHARP[arm]
        cmd = ["dotnet", str(build / folder / "Store.dll")] if folder == "jit" else [str(build / folder / "Store")]
        return command("C#", [*cmd, str(PORTS["C#"])], work, connections), PORTS["C#"], extra
    if arm == "Go":
        return [str(build / "origin"), str(PORTS["Go"])], PORTS["Go"], {}
    return command(arm, nginx_command(build / "nginx", work, PORTS["nginx"]), work, connections), PORTS["nginx"], {}


def held(pids):
    return {kind: sum(memory(pid, "smaps_rollup", kind) for pid in pids) for kind in KINDS}


def sockets(pids):
    """Sockets the server holds, to see that the client has not left."""
    count = 0
    for pid in pids:
        for entry in Path(f"/proc/{pid}/fd").iterdir():
            try:
                count += os.readlink(entry).startswith("socket:")
            except FileNotFoundError:
                pass
    return count


def measure(arm, build, work, case):
    size, connections, warmup, requests = CASES[case]
    cmd, port, extra = launch(arm, build, work, connections)
    cmd = ["env", *(f"{name}={value}" for name, value in extra.items()), *cmd] if extra else cmd
    with server(cmd, port) as proc:
        # env replaces itself, so this is the server.
        assert "env" != Path(f"/proc/{proc.pid}/comm").read_text().strip()
        pids = processes(proc.pid)
        # Let it close the connection that asked whether it was up.
        time.sleep(.1)
        ready, own = held(pids), sockets(pids)
        store(port, (bytes(range(256)) * (size // 256 + 1))[:size])
        clocks = [process_clock(pid) for pid in pids]
        args = [build / "load", port, "/stored-body", size, connections, 4, warmup, requests]
        with subprocess.Popen([*map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            assert client.stdout.readline() == "ready\n", arm
            begin = sum(clock() for clock in clocks)
            client.stdin.write("go\n")
            client.stdin.flush()
            line = client.stdout.readline().strip()
            spent = sum(clock() for clock in clocks) - begin
            after = held(pids)
            assert sockets(pids) - own >= connections, f"{arm}: the connections were not open"
            # The client keeps its connections open until it gets a byte.
            client.stdin.write("x")
            client.stdin.close()
            assert client.wait(TIMEOUT) == 0
        assert proc.poll() is None
        peak = sum(memory(pid, "status", "VmHWM") for pid in pids)
        time.sleep(1)
        closed = held(pids)
    n, wall, p50, p99, dials = line.split(",")
    n, wall = int(n), int(wall)
    assert n == requests
    return dict(cpu_us=round(spent / n / 1000, 2), rps=round(n * 1e9 / wall), p50_us=p50, p99_us=p99, dials=dials,
                ready_kib=ready["Pss"], ready_anon_kib=ready["Pss_Anon"], after_kib=after["Pss"],
                after_anon_kib=after["Pss_Anon"], after_file_kib=after["Pss_File"],
                closed_kib=closed["Pss"], peak_rss_kib=peak)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--arm", action="append")
    args = parser.parse_args()
    for name in os.environ:
        assert not name.upper().startswith(("DOTNET_GC", "COMPLUS_GC")), f"unset {name}"
    writer = None
    for turn in range(1, args.rounds + 1):
        for case in args.case or CASES:
            arms = [arm for arm in [*CSHARP, *OTHERS] if not args.arm or arm in args.arm]
            random.Random(f"{turn} {case}").shuffle(arms)
            for arm in arms:
                with tempfile.TemporaryDirectory() as work:
                    row = dict(round=turn, case=case, server=arm, **measure(arm, args.build.resolve(), Path(work), case))
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                sys.stdout.flush()


if __name__ == "__main__":
    main()
