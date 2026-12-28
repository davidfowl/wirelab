"""Count system calls over a complete process lifetime, without timing it."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
import time

from .scale import run, PINS, require

BALANCED = "646b95a3329e672c9863caa0d79e9d857ee78cf974eac187c23c4935ea338d3b"


def summary(lines):
    counts = {}
    for line in lines:
        parts = line.split()
        if not parts or not parts[0].isdigit():
            continue
        calls, *errors, name = parts
        require(name not in counts and len(errors) <= 1, "unexpected summary")
        counts[name] = [int(calls), int(errors[0]) if errors else 0]
    total = counts.pop("total")
    require(total == list(map(sum, zip(*counts.values()))) and total[0] > 0, "incomplete trace")
    return counts


def trial(program, driver, count):
    with ExitStack() as stack:
        dest = Path(stack.enter_context(TemporaryDirectory())) / "calls"
        sock = stack.enter_context(socket.socket())
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        if count:
            sock.setblocking(False)
            sock.listen(128)
            fds = [sock.fileno(), *(stack.enter_context(sock.dup()).fileno() for _ in range(count-1))]
            args = ["512", *map(str, fds)]
        else:
            sock.close()
            fds, args = [], [str(port)]
        proc = subprocess.Popen(["strace", "-f", "-qq", "-c", "-U", "calls,errors,name",
                                 "-o", dest, program, *args], pass_fds=fds, start_new_session=True)
        try:
            for n in range(100):
                try:
                    run.store(port, bytes(range(3)))
                    break
                except ConnectionRefusedError:
                    if n == 99 or proc.poll() is not None:
                        raise
                    time.sleep(.01)
            out = subprocess.check_output([driver, str(port), "100", "20"], input="go\n",
                                          text=True, timeout=30)
            ready, done, trace = out.splitlines()
            require((ready, done) == ("ready", "done") and proc.poll() is None, "server or driver")
            checked = run.summarize(json.loads(trace), 100, 20)["checked"]
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=10)
        return dict(checked=checked, calls=summary(dest.read_text().splitlines()))


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", type=Path, nargs=3, metavar=("ACTIVE", "BLOOD", "HYPER"))
    args = p.parse_args()
    arms = {"one": 1, "four": 4, "Hyper": 0}
    pins = dict(one=BALANCED, four=BALANCED, Hyper=PINS["Hyper"])
    if args.capture:
        driver, blood, hyper = (f.resolve() for f in args.capture)
        require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "use CPUs 0-3")
        with args.file.open("x") as stream:
            for name, count in arms.items():
                program = blood if count else hyper
                require(sha256(program.read_bytes()).hexdigest() == pins[name] and
                        sha256(driver.read_bytes()).hexdigest() == PINS["active"], "changed build")
                data = trial(program, driver, count)
                print(json.dumps(dict(arm=name, sha256=pins[name], driver=PINS["active"], **data)),
                      file=stream, flush=True)
    for name, line in zip(arms, args.file.read_text().splitlines(), strict=True):
        row = json.loads(line)
        require((row["arm"], row["sha256"], row["driver"], row["checked"]) ==
                (name, pins[name], PINS["active"], 2000), "unexpected run")
        print(name, sorted(row["calls"].items(), key=lambda pair: -pair[1][0])[:9])
