"""Measure GET / on disposable .NET builds. Run from the repository root."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.library import memory, process_clock
from tests.interop import server
from tests.server.admission.probe import ROOT, instrument

from .build import ARMS

EXAMPLE = Path("examples/csharp/bin/Release/net11.0/Example.dll")
# bench/load.go checks 100 replies per connection, including Connection: close.
PER_CONNECTION = 100
WARMUP, REQUESTS = 4800, 9600
PORT = 18193  # Serialized with other local listeners by tests.interop.server.
TIMEOUT = 90


def schedule(repeat):
    # In four rounds every arm occupies every position once, and every
    # ordered pair are neighbours once. Alternate the condition order.
    conditions = [(lanes, inline) for lanes in (1, 16) for inline in (0, 1)]
    blocks = [[ARMS[(i + offset) % 4] for offset in (0, 1, 3, 2)] for i in range(4)]
    if repeat:
        blocks += blocks[::-1]
    for number, arms in enumerate(blocks, 1):
        for lanes, inline in conditions:
            for position, arm in enumerate(arms, 1):
                yield number, lanes, inline, position, arm
        conditions.reverse()


def build_load(work):
    # Keep the existing Go protocol checks. Pause outside its timed
    # interval so the parent can sample both process clocks before sorting.
    src = work / "load.go"
    shutil.copy(ROOT / "bench/load.go", src)
    instrument(src, [
        ('request := []byte("GET /health HTTP/1.1', 'request := []byte("GET / HTTP/1.1'),
        (r'want := []byte("ok\n")', 'want := []byte("Hello World!")'),
        ("t := time.Now()", r'''control := bufio.NewReader(os.Stdin)
    fmt.Println("ready")
    _, err = control.ReadString('\n')
    check(err)
    t := time.Now()'''),
        ("elapsed := time.Since(t).Seconds()", r'''elapsed := time.Since(t).Seconds()
    fmt.Println("done")
    _, err = control.ReadString('\n')
    check(err)'''),
    ])
    binary = work / "load"
    subprocess.run(["go", "build", "-o", binary, src], check=True, timeout=180)
    return binary


def read(client, message):
    if not select.select([client.stdout], [], [], TIMEOUT)[0] or client.stdout.readline() != message + "\n":
        raise RuntimeError(f"load driver did not signal {message}")


def trial(binary, load, lanes, inline, listener, sender, warm, count):
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="2", DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=str(inline))
    command = ["taskset", "-c", listener, "dotnet", binary, str(PORT)]

    def drive(n):
        rounds, extra = divmod(n, lanes * PER_CONNECTION)
        if extra or not rounds:
            raise ValueError("incomplete lane")
        return ["taskset", "-c", sender, load, str(PORT), str(lanes), str(rounds), "hello"]

    with server(command, PORT, env=env) as proc:
        warmup = subprocess.run(drive(warm), input="go\nsort\n", stdout=subprocess.PIPE,
                                text=True, check=True, timeout=TIMEOUT)
        if int(warmup.stdout.splitlines()[-1].split(",")[0]) != warm:
            raise RuntimeError("incomplete warmup")
        clock = process_clock(proc.pid)
        with subprocess.Popen(drive(count), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            try:
                read(client, "ready")
                load_clock = process_clock(client.pid)
                rss = memory(proc.pid, "status", "VmRSS")
                start, began = clock(), load_clock()
                client.stdin.write("go\n")
                client.stdin.flush()
                read(client, "done")
                used, paid = clock() - start, load_clock() - began
                end = memory(proc.pid, "status", "VmRSS")
                peak = memory(proc.pid, "status", "VmHWM")
                output, _ = client.communicate("sort\n", timeout=TIMEOUT)
                if client.returncode or proc.poll() is not None:
                    raise RuntimeError("driver or listener failed")
            finally:
                if client.poll() is None:
                    client.kill()
    successes, seconds, rate, p50, p95, p99 = output.strip().split(",")
    if int(successes) != count or min(used, paid) <= 0:
        raise RuntimeError("incomplete sample")
    return dict(warmup=warm, requests=count, seconds=float(seconds), rps=float(rate),
                server_cpu_ns=used, client_cpu_ns=paid, server_us=round(used / count / 1000, 3),
                client_us=round(paid / count / 1000, 3), p50_us=float(p50), p95_us=float(p95),
                p99_us=float(p99), rss_before_kib=rss, rss_after_kib=end, peak_kib=peak)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--repeat", action="store_true", help="also repeat in reverse order")
    parser.add_argument("--smoke", action="store_true", help="one short round only")
    args = parser.parse_args()
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus) < 4:
        parser.error("need four allowed CPUs")
    listener, sender = (",".join(map(str, cpus[i:i + 2])) for i in (0, 2))
    binaries = {arm: args.work / arm / EXAMPLE for arm in ARMS}
    hashes = {arm: hashlib.sha256(path.with_name("Http11.dll").read_bytes()).hexdigest()
              for arm, path in binaries.items()}
    warm, count = (1600, 1600) if args.smoke else (WARMUP, REQUESTS)
    with TemporaryDirectory() as tmp:
        load = build_load(Path(tmp))
        for number, lanes, inline, position, arm in schedule(args.repeat):
            if args.smoke and number > 1:
                break
            row = dict(round=number, lanes=lanes, inline=inline, position=position, arm=arm,
                       sha256=hashes[arm], server_cpus=listener, client_cpus=sender)
            print(number, lanes, inline, position, arm, file=sys.stderr, flush=True)
            try:
                row.update(trial(binaries[arm], load, lanes, inline, listener, sender, warm, count))
            except Exception as error:
                print(json.dumps(dict(row, error=type(error).__name__)), flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
