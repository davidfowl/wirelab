"""Count server syscall entries around a short, verified batch of reused GETs."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import random
import re
import signal
import subprocess
import tempfile

from bench.scale.run import CASES, PATH, SENDERS, command, store
from comparison.boundary.run import PORTS, TIMEOUT, nginx_command, programs
from tests.interop import server

CASES_TO_TRACE = ("3 B", "64 KiB", "100 open")
ENGINES = ("Blood", "Rattle", "nginx x4")
REQUESTS = 200


def build_client(folder):
    # Keep the scale client's scheduler and validation. Print wall-clock
    # boundaries only after the last checked reply, before the process exits.
    source = Path("bench/scale/main.go").read_text()
    line = "wall := time.Since(start).Nanoseconds()"
    assert source.count(line) == 1
    start = "start := time.Now()"
    assert source.count("\n\t" + start) == 1
    source = source.replace("\n\t" + start, "\n\ttime.Sleep(time.Duration(number(8)) * time.Millisecond)\n\t" + start)
    path = folder / "load.go"
    path.write_text(source.replace(line, 'fmt.Println(start.UnixNano(), time.Now().UnixNano())\n\t' + line))
    binary = folder / "load"
    subprocess.run(["go", "build", "-o", binary, path], check=True)
    return binary


def batch(client, port, size, connections, pause_ms):
    args = (port, PATH, size, connections, SENDERS, connections, REQUESTS, pause_ms)
    done = subprocess.run([client, *map(str, args)], input="go\n", stdout=subprocess.PIPE,
                          check=True, text=True, timeout=30)
    ready, window, result = done.stdout.splitlines()
    begin, end = map(int, window.split())
    n, _, _, _, dials = result.split(",")
    assert ready == "ready" and int(n) == REQUESTS and int(dials) == 0 and begin < end, done
    return begin, end


def counts(lines, begin, end):
    result = Counter()
    for line in lines:
        stamp, call = line.split(maxsplit=1)
        seconds, nanos = stamp.split(".")
        assert len(nanos) == 9, stamp
        if not begin <= int(seconds + nanos) < end or call.startswith(("--- ", "+++ ")):
            continue
        match = re.match(r"(\w+)\(", call)
        assert match, line
        name = match[1]
        if name in ("fcntl", "setsockopt"):
            option = call.split(", ")[1 if name == "fcntl" else 2].split(")")[0]
            assert re.fullmatch(r"\w+", option), option
            name += "/" + option
        error = re.search(r" = (?:-1|\?) (\w+)", call)
        result[name if not error else f"{name}/{error[1]}"] += 1
    return result


def children(work, parent):
    # This also works on kernels without /proc/PID/task/PID/children.
    result = []
    for path in work.glob("calls.*"):
        tid = int(path.suffix[1:])
        try:
            status = Path(f"/proc/{tid}/status").read_text()
        except FileNotFoundError:
            continue
        ids = dict(re.findall(r"^(PPid|Tgid):\s+(\d+)", status, re.MULTILINE))
        if int(ids["Tgid"]) == tid and int(ids["PPid"]) == parent:
            result.append(tid)
    return result


def trial(work, client, engine, case, nginx, rattle, pause_ms):
    size, connections, *_ = CASES[case]
    port = PORTS["nginx" if engine == "nginx x4" else engine]
    if engine == "nginx x4":
        cmd = nginx_command(nginx, work, port)
    else:
        cmd = programs(work)[engine]
        if engine == "Rattle":
            cmd[0] = str(rattle.resolve())
    launch = command(engine, cmd, work, connections)
    trace = ["strace", "-ff", "--kill-on-exit", "--absolute-timestamps=unix,ns",
             "-s", "0", "-o", work / "calls", *launch]
    with server(trace, port) as tracer:
        pid, = children(work, tracer.pid)
        try:
            store(port, (bytes(range(256)) * (size // 256 + 1))[:size])
            assert len(children(work, pid)) == (4 if engine == "nginx x4" else 0)
            begin, end = batch(client, port, size, connections, pause_ms)
        finally:
            # Stop the tracee first. Wait for strace to flush every thread's file.
            os.kill(pid, signal.SIGTERM)
            tracer.wait(TIMEOUT)
    total = Counter()
    for path in work.glob("calls.*"):
        with path.open() as lines:
            total.update(counts(lines, begin, end))
    assert total["sendmsg"] + total["sendto"] + total["sendfile"] >= REQUESTS, total
    return dict(case=case, server=engine, requests=REQUESTS, calls=dict(sorted(total.items())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--rattle", type=Path, default=Path(programs(None)["Rattle"][0]))
    parser.add_argument("--pause-ms", type=int, choices=(0, 250), default=250)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        client = build_client(Path(folder))
        for repeat in range(1, 4):
            for case in CASES_TO_TRACE:
                order = list(ENGINES)
                random.Random(f"{repeat} {case}").shuffle(order)
                for engine in order:
                    with tempfile.TemporaryDirectory() as work:
                        row = trial(Path(work), client, engine, case, args.nginx, args.rattle, args.pause_ms)
                    print(json.dumps(dict(pause_ms=args.pause_ms, repeat=repeat, **row)), flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    main()
