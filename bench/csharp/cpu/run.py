"""Profile the ordinary store on the three-byte, four-sender scale workload."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile

from bench.library import process_clock
from bench.scale.active.run import plan
from bench.scale.idle.run import launch
from bench.scale.run import CASES, PATH, SENDERS
from .threads import attribute, snapshot

SERVERS = ("C#", "C# repeat", "Go", "nginx x4")
MATCHED = ("C#", "Go", "nginx x4")
SIZE, CONNECTIONS, WARMUP, COUNT = CASES["3 B"]
TRACE_COUNT = 2048
OVERRIDES = ("DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS",
             "DOTNET_SYSTEM_NET_SOCKETS_THREAD_COUNT", "DOTNET_ThreadPool_UnfairSemaphoreSpinLimit")


def driver(folder, matched=False):
    # Keep all sockets alive while taking the closing CPU snapshot and
    # detaching strace. The stock scale client exits after its report.
    source = (Path(__file__).parents[2] / "scale/main.go").read_text()
    anchor = 'dials.Load())\n}'
    if source.count(anchor) != 1:
        raise ValueError("check driver exit barrier")
    src = folder / 'main.go'
    src.write_text(source.replace(anchor, 'dials.Load())\n\t_, err = bufio.NewReader(os.Stdin).ReadByte()\n\tmust(err)\n}'))
    if matched:
        patched = folder / "matched.go"
        subprocess.run(["patch", "--batch", "--silent", "-o", patched, src,
                        Path(__file__).with_name("matched.patch")], check=True)
        src = patched
    subprocess.run(["go", "build", "-o", folder / "load", src], check=True)
    return folder / "load"


def line(proc):
    if not select.select([proc.stdout], [], [], 90)[0]:
        raise TimeoutError("load generator")
    result = proc.stdout.readline()
    if not result:
        raise RuntimeError("load generator stopped")
    return result.strip()


def trial(load, server, port, pids, trace):
    if trace:
        from .calls import count_calls
    count = TRACE_COUNT if trace else COUNT
    clocks = [process_clock(pid) for pid in pids]
    cmd = [load, *map(str, (port, PATH, SIZE, CONNECTIONS, SENDERS, WARMUP, count))]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
        try:
            if line(client) != "ready":
                raise ValueError("warmup failed")
            with count_calls(pids) if trace else nullcontext() as calls:
                if not trace:
                    first = snapshot(pids)
                    start = sum(clock() for clock in clocks)
                client.stdin.write("go\n")
                client.stdin.flush()
                result = line(client)
                if not trace:
                    cpu = sum(clock() for clock in clocks) - start
                    last = snapshot(pids)
            client.stdin.write("x")
            client.stdin.close()
            if client.wait(timeout=10):
                raise RuntimeError("client failed")
        finally:
            if client.poll() is None:
                client.kill()
                client.wait()
    n, wall, p50, p99, dials = result.split(",")
    if int(n) != count:
        raise ValueError("wrong request count")
    row = dict(server=server, checked=count, redials=int(dials))
    if trace:
        return dict(row, calls=calls)
    return dict(row, cpu_ns=cpu, wall_ns=int(wall), p50_us=float(p50), p99_us=float(p99),
                **attribute(pids, first, last, cpu))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go-origin", type=Path, required=True)
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=5)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--trace", action="store_true")
    mode.add_argument("--age", action="store_true", help="three windows in the same C# server process")
    mode.add_argument("--matched", action="store_true", help="same lifetime and three windows per store")
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1 or any(k in os.environ for k in OVERRIDES):
        parser.error("enable assertions, use positive rounds and remove runtime dispatch overrides")
    with tempfile.TemporaryDirectory() as folder:
        load = driver(Path(folder), args.matched)
        servers = ("C#",) if args.age else MATCHED if args.matched else SERVERS
        for n, _, name in plan(args.rounds, servers, [CONNECTIONS]):
            engine = "C#" if name == "C# repeat" else name
            with launch(engine, CONNECTIONS, args.go_origin, args.nginx) as (port, pids):
                for window in range(1, 4 if args.age or args.matched else 2):
                    row = trial(load, name, port, pids, args.trace)
                    if args.age or args.matched:
                        row["window"] = window
                    print(json.dumps(dict(round=n, **row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
